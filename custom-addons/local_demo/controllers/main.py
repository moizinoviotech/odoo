import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
from pathlib import Path
from urllib.parse import urlencode

import odoo
import odoo.modules.db
import odoo.modules.registry
from odoo import SUPERUSER_ID, api, http
from odoo.http import request
from odoo.http.session import authenticate, logout as clear_session, save_session

from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.web.controllers.session import Session
from odoo.addons.website.controllers.main import Website

from odoo.addons.local_demo.models.trial_cleanup import (
    record_trial_creation,
    registry_entry,
    update_trial_enter_key,
)

_logger = logging.getLogger(__name__)

# Trial page app checkboxes -> community modules. Enterprise-only apps
# (helpdesk, planning, sign, studio, ...) have no community counterpart
# and are silently skipped.
APP_MODULES = {
    "app_website": "website",
    "app_website_sale": "website_sale",
    "app_website_blog": "website_blog",
    "app_website_forum": "website_forum",
    "app_website_slides": "website_slides",
    "app_website_event": "website_event",
    "app_crm": "crm",
    "app_sale_management": "sale_management",
    "app_account": "account",
    "app_stock": "stock",
    "app_project": "project",
    "app_purchase": "purchase",
    "app_mrp": "mrp",
    "app_point_of_sale": "point_of_sale",
    "app_pos_restaurant": "pos_restaurant",
    "app_survey": "survey",
    "app_mass_mailing": "mass_mailing",
    "app_mass_mailing_sms": "mass_mailing_sms",
    "app_timesheet_grid": "hr_timesheet",
    "app_fleet": "fleet",
    "app_maintenance": "maintenance",
    "app_repair": "repair",
    "app_hr": "hr",
    "app_hr_recruitment": "hr_recruitment",
    "app_hr_attendance": "hr_attendance",
    "app_hr_holidays": "hr_holidays",
    "app_hr_expense": "hr_expense",
    "app_helpdesk": "x_enterprise_apps",
    "app_knowledge": "x_enterprise_apps",
    "app_documents": "x_enterprise_apps",
    "app_planning": "x_enterprise_apps",
    "app_approvals": "x_enterprise_apps",
    "app_sign": "x_enterprise_apps",
    "app_sale_subscription": "x_enterprise_apps",
    "app_sale_renting": "x_enterprise_apps",
    "app_planning_field_service": "x_enterprise_apps",
    "app_appointment": "x_enterprise_apps",
    "app_quality_control": "x_enterprise_apps",
    "app_social": "x_enterprise_apps",
    "app_hr_appraisal": "x_enterprise_apps",
    "app_hr_payroll": "x_enterprise_apps",
    "app_accountant": "x_enterprise_apps",
    "app_equity": "x_enterprise_apps",
    "app_esg": "x_enterprise_apps",
    "app_web_studio": "x_enterprise_apps",
}

# Display names for the loading screen's typewriter (odoo.com types the
# picked app names while the trial is being built).
APP_TITLES = {
    "app_website": "Website",
    "app_website_sale": "eCommerce",
    "app_website_blog": "Blog",
    "app_website_forum": "Forum",
    "app_website_slides": "eLearning",
    "app_website_event": "Events",
    "app_crm": "CRM",
    "app_sale_management": "Sales",
    "app_account": "Invoicing",
    "app_stock": "Inventory",
    "app_project": "Project",
    "app_purchase": "Purchase",
    "app_mrp": "Manufacturing",
    "app_point_of_sale": "Point of Sale",
    "app_pos_restaurant": "Restaurant",
    "app_survey": "Survey",
    "app_mass_mailing": "Email Marketing",
    "app_mass_mailing_sms": "SMS Marketing",
    "app_timesheet_grid": "Timesheets",
    "app_fleet": "Fleet",
    "app_maintenance": "Maintenance",
    "app_repair": "Repair",
    "app_hr": "Employees",
    "app_hr_recruitment": "Recruitment",
    "app_hr_attendance": "Attendances",
    "app_hr_holidays": "Time Off",
    "app_hr_expense": "Expenses",
    "app_helpdesk": "Helpdesk",
    "app_knowledge": "Knowledge",
    "app_documents": "Documents",
    "app_planning": "Planning",
    "app_approvals": "Approvals",
    "app_sign": "Sign",
    "app_sale_subscription": "Subscriptions",
    "app_sale_renting": "Rental",
    "app_planning_field_service": "Field Service",
    "app_appointment": "Appointments",
    "app_quality_control": "Quality",
    "app_social": "Social Marketing",
    "app_hr_appraisal": "Appraisals",
    "app_hr_payroll": "Payroll",
    "app_accountant": "Accounting",
    "app_equity": "Equity",
    "app_esg": "ESG",
    "app_web_studio": "Studio",
}


def _trial_app_titles(apps):
    """App checkbox keys -> display names for the loading typewriter."""
    titles = []
    for key in (apps or "").split(","):
        key = key.strip()
        if not key:
            continue
        titles.append(APP_TITLES.get(key) or key.replace("app_", "").replace("_", " ").title())
    return titles or ["Odoo"]

# Trial page apps of the "website" category: these open the website
# configurator; every other app opens its own home screen.
WEBSITE_APP_KEYS = {
    "app_website",
    "app_website_sale",
    "app_website_blog",
    "app_website_forum",
    "app_website_slides",
    "app_website_event",
}

# Apps whose backend menus are defined by another module: the Sales menus
# live in "sale", and Restaurant extends the Point of Sale app.
MENU_MODULE = {
    "app_sale_management": "sale",
    "app_pos_restaurant": "point_of_sale",
    "app_helpdesk": "x_enterprise_apps",
    "app_knowledge": "x_enterprise_apps",
    "app_documents": "x_enterprise_apps",
    "app_planning": "x_enterprise_apps",
    "app_approvals": "x_enterprise_apps",
    "app_sign": "x_enterprise_apps",
    "app_sale_subscription": "x_enterprise_apps",
    "app_sale_renting": "x_enterprise_apps",
    "app_planning_field_service": "x_enterprise_apps",
    "app_appointment": "x_enterprise_apps",
    "app_quality_control": "x_enterprise_apps",
    "app_social": "x_enterprise_apps",
    "app_hr_appraisal": "x_enterprise_apps",
    "app_hr_payroll": "x_enterprise_apps",
    "app_accountant": "x_enterprise_apps",
    "app_equity": "x_enterprise_apps",
    "app_esg": "x_enterprise_apps",
    "app_web_studio": "x_enterprise_apps",
}

# Legacy shared demo database, kept for /demo/start (direct entry without
# a domain). Real trials get their own freshly created database named
# after the picked domain and served on <domain>.localhost, exactly like
# odoo.com serves each trial on its own <domain>.odoo.com subdomain.
LEGACY_DB = "odoo_demo"
# Pre-built database with all common apps installed; new trials are cloned
# from it in ~2s instead of installing 45 modules every time.
TEMPLATE_DB = "trial_template"

# Names a trial database may never take (system databases, the legacy db).
_RESERVED_DB_NAMES = {"postgres", "template0", "template1", LEGACY_DB, TEMPLATE_DB}

_LOCAL_ADDRS = ("127.0.0.1", "::1")

# dbname -> {"status": "creating" | "ready" | "error", "error": str}
_TRIAL_BUILDS = {}

_PROGRESS_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Odoo</title>
<style>
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 300; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-300.ttf") format("truetype"); }
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 400; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-400.ttf") format("truetype"); }
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 500; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-500.ttf") format("truetype"); }
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 600; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-600.ttf") format("truetype"); }
  html, body { height: 100%; margin: 0; }
  body.loading-screen {
    min-height: 100vh;
    display: flex; align-items: center; justify-content: center;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    position: relative; overflow: hidden;
  }
  .bg-white { background: #FFFFFF; color: #212529; }
  .bg-900 { --background-color: #111827; --color: #FFFFFF; background-color: #111827 !important; color: #FFFFFF; }
.loading-screen{min-height: 100%; transition: background 1.5s ease;}
  .loading-screen .o_typewrite_wrap{border-right: 0.08em solid black; -webkit-animation: 1s blink step-end infinite; animation: 1s blink step-end infinite;}
  .loading-screen .o_pyro{position: absolute; top: 0; left: 0; bottom: 0; right: 0; overflow: hidden;}
  .loading-screen .o_pyro:before, .loading-screen .o_pyro:after{content: ""; width: 4px; height: 4px; position: absolute; border-radius: 100%; box-shadow: 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff, 0 0 #fff; animation: 0.8s o_pyro_explode ease-out infinite backwards, 0.8s o_pyro_gravity ease-in infinite backwards, 4s o_pyro_flowing linear infinite backwards;}
  .loading-screen .o_pyro:after{animation-delay:1.25s,1.25s,1.25s;animation-duration:1.25s,1.25s,6.25s;}
  @keyframes o_pyro_explode{to{box-shadow: 11px -298px #ff1a00, 199px -35px #ff3300, -52px -110px #ff4d00, -51px 35px #ff6600, 185px -301px #ff8000, -145px 35px #ff9900, -130px -37px #ffb300, -3px 39px #ffcc00, -1px -24px #ffe600, -63px -241px yellow, 161px 11px #e6ff00, 246px -128px #ccff00, 111px -112px #b3ff00, -53px 64px #99ff00, -5px 19px #80ff00, 99px 42px #66ff00, -120px -320px #4dff00, -9px -363px #33ff00, 106px -390px #1aff00, -28px -411px lime, -169px -26px #00ff1a, 102px -113px #00ff33, 63px -56px #00ff4d, -119px -291px #00ff66, -85px 7px #00ff80, -115px 42px #00ff99, 66px -337px #00ffb3, -68px -142px #00ffcc, -142px -18px #00ffe6, -170px -304px cyan, 180px -62px #00e6ff, -176px -172px #00ccff, 201px -121px #00b3ff, -108px -287px #0099ff, 163px -313px #0080ff, 145px -189px #0066ff, 125px -142px #004dff, -43px -7px #0033ff, -58px -116px #001aff, -164px -28px blue, 55px -225px #1a00ff, -92px -217px #3300ff, -153px -139px #4d00ff, 0px -409px #6600ff, 82px 60px #8000ff, -131px -259px #9900ff, -148px -349px #b300ff, 162px -317px #cc00ff, 10px -394px #e600ff, -165px -20px magenta, 57px -35px #ff00e6, 117px -307px #ff00cc, 144px -366px #ff00b3, -169px -303px #ff0099, 77px -45px #ff0080, -61px 40px #ff0066, 10px -268px #ff004d, 136px -89px #ff0033, 73px -67px #ff001a, -215px -145px red;}}
  @keyframes o_pyro_gravity{to{transform: translateY(200px); opacity: 0;}}
  @keyframes o_pyro_flowing{0%, 19.9%{margin-top: 10%; margin-left: 40%;}20%, 39.9%{margin-top: 40%; margin-left: 30%;}40%, 59.9%{margin-top: 20%; margin-left: 70%;}60%, 79.9%{margin-top: 30%; margin-left: 20%;}80%, 99.9%{margin-top: 30%; margin-left: 80%;}}
  @keyframes blink{50%{border-color:transparent;}}
  .content { text-align: center; max-width: 900px; width: 100%; padding: 24px; position: relative; z-index: 2; }
  .o_messages { position: relative; height: 130px; }
  .o_start_trial_message { position: absolute; left: 0; right: 0; top: 20px; opacity: 0; font-size: 2.6rem; font-weight: 600; line-height: 1.3; letter-spacing: -0.5px; }
  .o_typewrite_wrap { border-right-color: currentColor !important; }
  .o_start_trial_final_message { display: none; }
  #error { position: relative; z-index: 2; text-align: center; max-width: 560px; padding: 24px; }
  #error p { font-size: 1.15rem; line-height: 1.6; white-space: pre-line; }
  .retry { display: inline-block; margin-top: 1rem; color: #fff; background: #714B67; padding: .6rem 1.8rem; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: .95rem; }
  .retry:hover { background: #5d3a52; }
</style>
</head>
<body class="loading-screen bg-white">
  <div class="content">
    <div class="o_messages">
      <div class="o_start_trial_message" data-delay="400" data-duration="2000">Creating your database&hellip;</div>
      <div class="o_start_trial_message" data-delay="500" data-duration="3600" data-has-typewrite="1">Installing <span class="o_typewrite" data-apps="__APPS_JSON__"><span class="o_typewrite_wrap"><span class="o_typewrite_content"></span></span></span></div>
      <div class="o_start_trial_message" data-delay="400" data-duration="2000">Setting up your workspace&hellip;</div>
      <div class="o_start_trial_message" data-delay="400" data-duration="2000">Almost there&hellip;</div>
    </div>
    <div class="o_start_trial_final_message">Your database is ready!</div>
    <div id="build_step" style="margin-top:18px;font-size:.95rem;opacity:.65;min-height:1.4em;font-weight:400;"></div>
  </div>
  <div class="o_pyro" style="opacity:0;display:none"></div>
  <div id="error" style="display:none">
    <p id="error_detail"></p>
    <a class="retry" href="#" onclick="window.location.reload();return false;">Try again</a>
  </div>
<script>
  // Faithful port of odoo.com's TrialLoadingScreen interaction
  // (openerp_enterprise/start_trial/loading_screen.js) and its
  // trial_redirect.js polling, mapped onto /demo/status.
  var statusUrl = __STATUS_URL__;
  var enterUrl = __ENTER_URL__;
  var body = document.body;
  var finalMsg = document.querySelector(".o_start_trial_final_message").textContent;
  var messages = document.querySelectorAll(".o_start_trial_message");
  var isCompleted = false;

  function fadeBg() {
    body.classList.toggle("bg-white");
    body.classList.toggle("bg-900");
  }
  function pyroAnimate(pyroDuration) {
    pyroDuration = pyroDuration || 4000;
    var pyro = document.querySelector(".o_pyro");
    pyro.style.opacity = 0;
    pyro.style.display = "block";
    var fadeInDuration = 600, fadeOutDuration = 2000;
    var total = fadeInDuration + pyroDuration + fadeOutDuration;
    var frames = [
      { opacity: 1, offset: fadeInDuration / total },
      { opacity: 1, offset: (fadeInDuration + pyroDuration) / total },
      { opacity: 0, offset: 1 }
    ];
    pyro.animate(frames, { duration: total, fill: "forwards" });
  }
  function typeWrite(el) {
    var typing = {};
    var apps = JSON.parse(el.dataset.apps);
    typing.toType = apps.length > 0 ? apps : [finalMsg.trim()];
    typing.el = el;
    typing.loopNum = 0;
    typing.txt = "";
    typing.isDeleting = false;
    typing.tick = function () {
      var i = typing.loopNum % typing.toType.length;
      var fullTxt = typing.toType[i];
      if (typing.isDeleting) {
        typing.txt = fullTxt.substring(0, typing.txt.length - 1);
      } else {
        typing.txt = fullTxt.substring(0, typing.txt.length + 1);
      }
      el.querySelector(".o_typewrite_content").textContent = typing.txt;
      var delta = 200 - Math.random() * 100;
      if (typing.isDeleting) { delta /= 2; }
      if (!typing.isDeleting && typing.txt === fullTxt) {
        delta = 1000;
        typing.isDeleting = true;
      } else if (typing.isDeleting && typing.txt === "") {
        typing.isDeleting = false;
        typing.loopNum++;
        delta = 500;
        if (isCompleted || (i === typing.toType.length - 2)) {
          typing.toType = [finalMsg.trim()];
        }
      }
      setTimeout(function () {
        if (typing.txt != typing.toType[typing.toType.length - 1]) {
          typing.tick();
        }
      }, delta);
    };
    typing.tick();
  }
  function showMessage(i) {
    var message = messages[i % messages.length];
    var delay = Number(message.dataset.delay) || 0;
    var duration = Number(message.dataset.duration) || 1000;
    setTimeout(function () {
      message.animate(
        { opacity: 1, transform: "translateY(-20px)" },
        { duration: 300, fill: "forwards" }
      );
      if (message.dataset.hasTypewrite) { fadeBg(); }
      setTimeout(function () {
        if (message.dataset.hasTypewrite) {
          typeWrite(message.querySelector(".o_typewrite"));
        } else {
          message.animate(
            { opacity: 0, transform: "translateY(-30px)" },
            { duration: 500, fill: "forwards" }
          );
          if (!isCompleted) { showMessage(i + 1); }
        }
      }, duration);
    }, delay);
  }
  function onTrialBuilt() { isCompleted = true; }
  // ---- trial_redirect.js polling (min 5s on screen, exp backoff) ----
  var started = new Date().getTime();
  var MIN_MS = 5000;
  var retryCount = -1;
  function displayError(message) {
    document.querySelector(".content").style.display = "none";
    document.getElementById("error_detail").textContent =
      message || "It seems we couldn't bring your Odoo instance to you.";
    document.getElementById("error").style.display = "";
  }
  function redirect(url) {
    var delay = MIN_MS - (new Date().getTime() - started);
    onTrialBuilt();
    pyroAnimate(4000);
    setTimeout(function () { window.location.href = url; }, Math.max(delay, 0));
  }
  function poll() {
    fetch(statusUrl, { headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var stepEl = document.getElementById("build_step");
        if (data.step && stepEl && !isCompleted) { stepEl.textContent = data.step; }
        if (data.status === "ready") {
          redirect(enterUrl);
        } else if (data.status === "error") {
          displayError(data.error || "");
        } else {
          retryCount += 1;
          setTimeout(poll, 1500);
        }
      })
      .catch(function () {
        retryCount += 1;
        setTimeout(poll, 1500);
      });
  }
  fadeBg();
  pyroAnimate(4000);
  showMessage(0);
  poll();
</script>
</body>
</html>
"""


def _is_local():
    return request.httprequest.remote_addr in _LOCAL_ADDRS


_CONFIGURE_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Odoo</title>
<style>
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 400; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-400.ttf") format("truetype"); }
  @font-face { font-family: "Inter"; font-style: normal; font-weight: 600; font-display: swap; src: url("/local_demo/static/src/fonts/Inter-600.ttf") format("truetype"); }
  html, body { height: 100%; margin: 0; }
  body {
    min-height: 100vh; display: flex; align-items: center; justify-content: center;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    background: #fff; color: #212529;
  }
  .box { text-align: center; max-width: 560px; padding: 24px; }
  .spinner {
    width: 46px; height: 46px; margin: 0 auto 26px;
    border: 4px solid #e9d8e5; border-top-color: #714B67; border-radius: 50%;
    animation: spin 0.9s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  h1 { font-size: 1.7rem; font-weight: 600; margin: 0 0 10px; letter-spacing: -0.3px; }
  #step { font-size: 1rem; color: #6c757d; min-height: 1.5em; transition: opacity .3s; }
</style>
</head>
<body>
  <div class="box">
    <div class="spinner"></div>
    <h1>Setting up your website</h1>
    <div id="step">Installing your theme...</div>
  </div>
<script>
  var runUrl = __RUN_URL__;
  var nextUrl = __NEXT_URL__;
  var steps = [
    "Installing your theme...",
    "Generating your homepage...",
    "Writing your content with AI...",
    "Adding your products...",
    "Generating product photos with AI...",
    "Creating menus and pages...",
    "Almost there..."
  ];
  var i = 0, done = false;
  var el = document.getElementById("step");
  var timer = setInterval(function () {
    if (done) { return; }
    i = (i + 1) % steps.length;
    el.style.opacity = 0;
    setTimeout(function () { el.textContent = steps[i]; el.style.opacity = 1; }, 250);
  }, 2200);
  fetch(runUrl, { method: "POST", headers: { "Accept": "application/json" } })
    .then(function (r) { return r.json(); })
    .catch(function () { return {}; })
    .then(function () {
      done = true;
      clearInterval(timer);
      el.textContent = "Your Odoo is ready!";
      setTimeout(function () { window.location.href = nextUrl; }, 700);
    });
</script>
</body>
</html>
"""


def _db_exists(dbname):
    return dbname in odoo.modules.db.list_dbs(force=True)


def _wanted_modules(apps):
    """Trial page app keys -> community module names to install."""
    wanted = set()
    for key in (apps or "").split(","):
        module = APP_MODULES.get(key.strip())
        if module:
            wanted.add(module)
    return wanted


def _install_modules_blocking(dbname, wanted):
    """Install modules on a database outside of any request, waiting for
    each registry reload, until nothing is left uninstalled."""
    for _attempt in range(5):
        registry = odoo.modules.registry.Registry(dbname)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            Module = env["ir.module.module"]
            missing = Module.search([
                ("name", "in", sorted(wanted)),
                ("state", "=", "uninstalled"),
            ])
            if not missing:
                return
            _logger.info("local_demo: installing %s on %s", missing.mapped("name"), dbname)
            missing.button_immediate_install()


def _post_setup(dbname, name="", company="", email="", auto=False):
    """Apply the signup identity and full feature access, like an
    odoo.com trial database has."""
    registry = odoo.modules.registry.Registry(dbname)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        if company:
            main_company = env.ref("base.main_company", raise_if_not_found=False)
            if main_company:
                main_company.name = company
        admin = env.ref("base.user_admin")
        if name:
            admin.name = name
        if email:
            admin.email = email
        website = _installed_website(env)
        if website:
            if company:
                website.name = company
                if website.company_id:
                    website.company_id.name = company
            if auto:
                # AI Builder trials configure the website at first entry
                # (the configurator needs a live request); leave
                # configurator_done alone here so that apply still runs.
                pass
            # Do NOT reset this: re-entering an existing trial would reopen
            # the configurator and create another website with the same name.
        # odoo.com trials run with full feature access; Odoo 20's
        # privilege split leaves the accounting dashboard hidden
        # ("Show Full Accounting Features" off) otherwise.
        group = env.ref("account.group_account_user", raise_if_not_found=False)
        if group and group not in admin.group_ids:
            admin.write({"group_ids": [(4, group.id)]})
        # Demo payment provider, so the shop checkout completes end to end.
        provider = env.ref("payment.payment_provider_demo", raise_if_not_found=False)
        if provider:
            provider.write({"active": True, "is_published": True})
        if email:
            # Like odoo.com, the signup gets a "your database is ready"
            # email; locally it lands in the demo mail sink.
            try:
                mail = env["mail.mail"].sudo().create({
                    "subject": f"Your Odoo trial for {company or dbname} is ready",
                    "email_to": email,
                    "email_from": "Odoo Trial <notifications@127.0.0.1>",
                    "body_html": (
                        f"<p>Hi {name or 'there'},</p>"
                        f"<p>Your trial database <b>{dbname}</b> is ready.</p>"
                        "<p>Login: <b>admin</b> / <b>admin</b> — "
                        f"<a href='http://{dbname}.localhost:8070/web/login'>Open your database</a></p>"
                    ),
                })
                mail.send(raise_exception=False)
            except Exception:
                _logger.exception("local_demo: trial-ready email failed for %s", dbname)
        cr.commit()


def _installed_website(env):
    """The website record, but only when the real website module is
    installed: base ships a stub "website" model without the configurator
    fields, so env["website"] alone is not a reliable check."""
    installed = env["ir.module.module"].sudo().search_count([
        ("name", "=", "website"),
        ("state", "=", "installed"),
    ])
    if not installed:
        return None
    return env["website"].search([], limit=1)


def _ensure_localhost_alias(dbname):
    """Make <dbname>.localhost resolve for the trial's own subdomain URL."""
    hosts = r"C:\Windows\System32\drivers\etc\hosts"
    alias = f"{dbname}.localhost"
    try:
        with open(hosts, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
        if alias not in text:
            with open(hosts, "a", encoding="utf-8") as f:
                f.write(f"127.0.0.1 {alias}\n")
    except Exception:
        pass


def _clone_from_template(dbname):
    """Copy the ready-made trial template at PostgreSQL speed, then copy
    its filestore: demo attachments (product images, website assets) live
    on disk, and the clone's ir_attachment rows point into the new
    database's own filestore directory."""
    import os
    import shutil

    import psycopg2
    from odoo.tools import config as _conf

    conn = psycopg2.connect(
        host=_conf["db_host"] or "127.0.0.1",
        port=_conf["db_port"] or 5432,
        user=_conf["db_user"] or "odoo",
        password=_conf["db_password"] or "1234",
        dbname="postgres",
    )
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "SELECT pg_terminate_backend(pid, 0) FROM pg_stat_activity WHERE datname = %s",
        (TEMPLATE_DB,),
    )
    cur.execute(f'CREATE DATABASE "{dbname}" TEMPLATE "{TEMPLATE_DB}"')
    conn.close()

    src = os.path.join(_conf["data_dir"], "filestore", TEMPLATE_DB)
    dst = os.path.join(_conf["data_dir"], "filestore", dbname)
    if os.path.isdir(src):
        shutil.copytree(src, dst, dirs_exist_ok=True)


def _build_trial_db(dbname, wanted, name, company, email, apps="", auto=False):
    state = _TRIAL_BUILDS[dbname]
    try:
        if TEMPLATE_DB in odoo.modules.db.list_dbs(force=True):
            state["step"] = "Creating your database..."
            _logger.info("local_demo: cloning %s from %s", dbname, TEMPLATE_DB)
            _clone_from_template(dbname)
        else:
            state["step"] = "Creating your database..."
            _logger.info("local_demo: creating trial database %s", dbname)
            odoo.modules.db.create(
                dbname,
                demo=False,
                user_login="admin",
                user_password="admin",
                lang="en_US",
            )
        # Selected apps install on BOTH paths: modules the template already
        # has are a fast no-op, the rest install normally.
        if wanted:
            state["step"] = f"Installing {len(wanted)} apps..."
            if "website" in wanted:
                wanted.add("local_demo")
            if "website_sale" in wanted:
                wanted.add("payment_demo")
            _install_modules_blocking(dbname, wanted)
        state["step"] = "Copying demo data and images..."
        _ensure_localhost_alias(dbname)
        record_trial_creation(dbname, email, apps, enter_key=state.get("enter_key", ""))
        state["step"] = "Applying your company settings..."
        _post_setup(dbname, name=name, company=company, email=email, auto=auto)
        state["step"] = "Your database is ready!"
        state["status"] = "ready"
        _logger.info("local_demo: trial database %s ready", dbname)
    except Exception as exc:
        _logger.exception("local_demo: trial build failed for %s", dbname)
        state["status"] = "error"
        state["error"] = str(exc)[:500]

MENU_XMLID = {
    "app_helpdesk": "x_enterprise_apps.menu_helpdesk_tickets",
    "app_knowledge": "x_enterprise_apps.menu_knowledge_articles",
    "app_documents": "x_enterprise_apps.menu_documents_files",
    "app_planning": "x_enterprise_apps.menu_planning_shifts",
    "app_approvals": "x_enterprise_apps.menu_approvals_requests",
    "app_sign": "x_enterprise_apps.menu_sign_requests",
    "app_sale_subscription": "x_enterprise_apps.menu_subscriptions_list",
    "app_sale_renting": "x_enterprise_apps.menu_rental_orders",
    "app_planning_field_service": "x_enterprise_apps.menu_field_service_tasks",
    "app_appointment": "x_enterprise_apps.menu_appointments_types",
    "app_quality_control": "x_enterprise_apps.menu_quality_checks",
    "app_social": "x_enterprise_apps.menu_social_posts",
    "app_hr_appraisal": "x_enterprise_apps.menu_appraisals_list",
    "app_hr_payroll": "x_enterprise_apps.menu_payroll_payslips",
    "app_accountant": "x_enterprise_apps.menu_accounting_reports",
    "app_equity": "x_enterprise_apps.menu_equity_esg_reports",
    "app_esg": "x_enterprise_apps.menu_equity_esg_reports",
    "app_web_studio": "x_enterprise_apps.menu_studio_models",
}


def _app_home_url(env, app_keys):
    """Backend URL of the first selected app's home screen, resolved
    exactly like clicking the app in Odoo's app switcher: depth-first
    through the root menu's children in menu order, the first menu with
    an action wins (CRM -> My Pipeline, Sales -> Quotations, ...)."""
    IrData = env["ir.model.data"].sudo()
    for key in app_keys:
        # Enterprise-app substitutes land on their own screen, not the
        # first menu of the shared module.
        direct = MENU_XMLID.get(key)
        if direct:
            menu = env.ref(direct, raise_if_not_found=False)
            if menu and menu.action:
                return "/odoo/action-" + str(menu.action.id)
        module = MENU_MODULE.get(key) or APP_MODULES.get(key)
        if not module:
            continue
        data = IrData.search([("module", "=", module), ("model", "=", "ir.ui.menu")])
        menus = env["ir.ui.menu"].sudo().browse(data.mapped("res_id")).exists()
        by_parent = {}
        for m in menus:
            by_parent.setdefault(m.parent_id.id, []).append(m)

        def first_action(menu):
            if menu.action:
                return menu
            for child in sorted(by_parent.get(menu.id, []),
                                key=lambda c: (c.sequence, c.id)):
                found = first_action(child)
                if found:
                    return found
            return None

        menu = None
        menu_ids = set(menus.ids)
        roots = sorted(
            (m for m in menus if m.parent_id.id not in menu_ids),
            key=lambda m: (m.parent_id.sequence, m.sequence, m.id),
        )
        for root in roots:
            menu = first_action(root)
            if menu:
                break
        if not menu:
            continue
        action = menu.action
        action_data = IrData.search(
            [("model", "=", action._name), ("res_id", "=", action.id)], limit=1
        )
        if action_data:
            return f"/odoo/action-{action_data.module}.{action_data.name}?menu_id={menu.id}"
        return f"/odoo/action-{action.id}?menu_id={menu.id}"
    return ""


def _landing_url(env, selected):
    """Where a fresh trial opens: the website configurator for the
    website apps (and when nothing was picked), the selected app's home
    screen otherwise."""
    website = _installed_website(env)
    if website and not website.configurator_done:
        # First entry into a website trial: odoo.com runs the configurator
        # once, then never again.
        if not selected or any(a in WEBSITE_APP_KEYS for a in selected):
            return "/website/configurator"
    if not selected:
        return "/odoo"
    return _app_home_url(env, selected) or "/odoo"


def _login_and_redirect(dbname, apps):
    """Send the visitor to the trial database's login page, then on to the
    right first screen after a successful login. Entering a trial requires
    the admin credentials like any other database — no silent login."""
    registry = odoo.modules.registry.Registry(dbname)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        selected = [a.strip() for a in (apps or "").split(",") if a.strip()]
        landing = _landing_url(env, selected)
    from urllib.parse import quote

    return request.redirect(f"/web/login?redirect={quote(landing, safe='')}")


def _pick_theme(selected):
    """Website theme for fully-automatic trials, by business type."""
    if "app_pos_restaurant" in selected:
        return "theme_bistro"
    if "app_website_slides" in selected:
        return "theme_aviato"
    return "theme_default"


def _load_openai_conf():
    conf = {}
    try:
        env_file = Path(__file__).resolve().parents[3] / ".env"
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                conf[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return conf


def _openai_json(system, user):
    """One JSON-mode chat call with the key from .env; None without a key."""
    conf = _load_openai_conf()
    api_key = conf.get("OPENAI_API_KEY", "")
    if not api_key:
        return None
    import requests

    model = conf.get("OPENAI_MODEL") or "gpt-4o-mini"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
    }
    if re.match(r"(gpt-[5-9]|o\d)", model):
        payload["max_completion_tokens"] = 1500
    else:
        payload["max_tokens"] = 1200
        payload["temperature"] = 0.7
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
        timeout=60,
    )
    if resp.status_code == 400:
        payload.pop("response_format", None)
        payload.pop("temperature", None)
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=60,
        )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    try:
        return json.loads(content)
    except ValueError:
        match = re.search(r"\{.*\}", content, re.S)
        return json.loads(match.group(0)) if match else None


def _openai_image(prompt_text):
    """One product photo from OpenAI's image API (b64), trying the
    available image models in order. None without a key / on failure.
    Set OPENAI_IMAGES=0 in .env to disable (each image costs credits)."""
    conf = _load_openai_conf()
    api_key = conf.get("OPENAI_API_KEY", "")
    if not api_key:
        return None
    if (conf.get("OPENAI_IMAGES") or "1").strip().lower() in ("0", "no", "off", "false"):
        return None
    import base64

    import requests

    attempts = (
        ("gpt-image-2.5-flare", {"quality": "low"}),
        ("gpt-image-2", {"quality": "low"}),
        ("gpt-image-2.6-flare", {}),
    )
    for model, extra in attempts:
        try:
            payload = {
                "model": model,
                "prompt": prompt_text,
                "n": 1,
                "size": "1024x1024",
                **extra,
            }
            resp = requests.post(
                "https://api.openai.com/v1/images/generations",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
                timeout=180,
            )
            if resp.status_code != 200:
                _logger.info(
                    "local_demo: image model %s failed: %s",
                    model, resp.text[:200],
                )
                continue
            item = resp.json()["data"][0]
            if item.get("b64_json"):
                return item["b64_json"]
            if item.get("url"):
                img = requests.get(item["url"], timeout=60)
                if img.ok:
                    return base64.b64encode(img.content).decode()
        except Exception:
            _logger.info("local_demo: image model %s errored", model, exc_info=True)
    return None


# Placeholder copy the configurator themes ship with; swapped for
# business-specific text generated from the AI Builder prompt.
_HERO_PLACEHOLDERS = [
    "Write one or two paragraphs describing your product, services or a specific feature.",
    "Write one or two paragraphs describing your product or services. To be successful your content needs to be useful to your readers.",
]
_SUB_PLACEHOLDERS = [
    "To be successful your content needs to be useful to your readers.",
]


def _personalize_website(env, prompt, selected):
    """Fill the generated website with content for THIS business: headline
    and texts from the prompt (OpenAI), plus the products/menu the business
    sells, so the trial opens with relevant data instead of placeholders."""
    if not (prompt or "").strip():
        return
    try:
        data = _openai_json(
            "You create launch content for a new business's Odoo website. "
            "Reply with ONLY JSON: {"
            '"hero_title": "catchy headline, max 6 words", '
            '"hero_subtitle": "one sentence about the business, max 22 words", '
            '"about_text": "two sentences about the business", '
            '"category": "one short shop category name for the products, '
            'e.g. Watches, Cakes, Gym Memberships", '
            '"products": [{"name": "...", "price": 0.0, "description": "one line"}]'
            "} with 8 realistic products or menu items this business sells, "
            "with realistic prices.",
            f"Business description: {prompt}",
        )
    except Exception:
        _logger.exception("local_demo: OpenAI content generation failed")
        return
    if not isinstance(data, dict):
        return
    website = _installed_website(env)
    if website:
        try:
            page = env["website.page"].sudo().search([
                ("url", "=", "/"), ("website_id", "=", website.id),
            ], limit=1)
            view = page.view_id if page else None
            if view:
                arch = view.with_context(website_id=website.id).arch_db or ""
                hero_title = str(data.get("hero_title") or "").strip()
                hero_sub = str(data.get("hero_subtitle") or "").strip()
                about = str(data.get("about_text") or "").strip()
                from html import escape as _esc

                if hero_title:
                    arch = re.sub(
                        r"(<h1[^>]*>).*?(</h1>)",
                        lambda m: m.group(1) + _esc(hero_title) + m.group(2),
                        arch, count=1, flags=re.S,
                    )
                for placeholder in _HERO_PLACEHOLDERS:
                    if placeholder in arch:
                        arch = arch.replace(
                            placeholder, _esc(hero_sub or about or placeholder), 1
                        )
                        break
                for placeholder in _SUB_PLACEHOLDERS:
                    if placeholder in arch:
                        arch = arch.replace(
                            placeholder, _esc(about or hero_sub or placeholder), 1
                        )
                        break
                view.with_context(website_id=website.id).write({"arch_db": arch})
        except Exception:
            _logger.exception("local_demo: homepage personalization failed")
    try:
        products = data.get("products") or []
        if products:
            installed = set(
                env["ir.module.module"].sudo().search([
                    ("name", "in", ["point_of_sale", "website_sale"]),
                    ("state", "=", "installed"),
                ]).mapped("name")
            )
            Product = env["product.template"].sudo()
            created = []
            for item in products[:10]:
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                try:
                    price = float(item.get("price") or 0)
                except (TypeError, ValueError):
                    price = 0.0
                vals = {
                    "name": name[:120],
                    "list_price": price,
                    "sale_ok": True,
                    "description_sale": str(item.get("description") or "")[:500],
                }
                if "website_sale" in installed:
                    vals["is_published"] = True
                if "point_of_sale" in installed:
                    vals["available_in_pos"] = True
                created.append(Product.create(vals))
            if created and "website_sale" in installed:
                # The shop should show THIS business's items, not the demo
                # furniture; demo products stay available in the backend.
                Product.search([
                    ("is_published", "=", True),
                    ("id", "not in", [p.id for p in created]),
                ]).write({"is_published": False})
                # One shop category for THIS business; the demo furniture
                # categories (Desks, Lamps, ...) go away, and so do the
                # demo attribute filters (Size, Fabric, Legs, ...).
                try:
                    cat_name = str(data.get("category") or "").strip()[:60]
                    Category = env["product.public.category"].sudo()
                    if cat_name:
                        cat = Category.create({"name": cat_name})
                        for product in created:
                            product.write({"public_categ_ids": [(4, cat.id)]})
                        Category.search([("id", "!=", cat.id)]).unlink()
                    env["product.attribute"].sudo().search([
                        ("visibility", "=", "visible"),
                    ]).write({"visibility": "hidden"})
                except Exception:
                    _logger.exception("local_demo: shop cleanup failed")
            if created:
                # Product photos from OpenAI's image API, a few in parallel;
                # without a key/quota the products simply keep no picture.
                # Threads only do HTTP - the ORM stays on this thread.
                from concurrent.futures import ThreadPoolExecutor

                jobs = [
                    (p.id, p.name, p.description_sale or "") for p in created
                ]

                def _photo(job):
                    product_id, name, desc = job
                    return product_id, _openai_image(
                        "Professional e-commerce product photograph of "
                        f"{name}. {desc} Clean simple background, "
                        "studio lighting, no text or watermark."
                    )

                try:
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        for product_id, b64 in pool.map(_photo, jobs):
                            if b64:
                                Product.browse(product_id).write(
                                    {"image_1920": b64}
                                )
                    # website_sale serves the shop from product.image
                    # records; sync them from the template images, else the
                    # gallery entries stay empty.
                    ProductImage = env["product.image"].sudo()
                    for product in created:
                        if not product.image_1920:
                            continue
                        for pic in ProductImage.search([
                            ("product_tmpl_id", "=", product.id),
                        ]):
                            if not pic.image_1024:
                                pic.write({"image_1920": product.image_1920})
                    # Windows has no libmagic, so the PNG uploads can be
                    # misdetected as SVG and browsers refuse to render them.
                    env.cr.execute(
                        "SELECT id FROM ir_attachment WHERE res_model IN "
                        "('product.template', 'product.image') "
                        "AND mimetype = 'image/svg+xml'"
                    )
                    att_ids = [row[0] for row in env.cr.fetchall()]
                    if att_ids:
                        env["ir.attachment"].sudo().browse(att_ids).write(
                            {"mimetype": "image/png"}
                        )
                except Exception:
                    _logger.exception("local_demo: product photos failed")
    except Exception:
        _logger.exception("local_demo: product generation failed")


def _auto_configure_website(env, cr, selected, prompt=""):
    """Run the website configurator server-side for AI Builder trials, so
    the generated homepage (hero, snippets, theme) exists without the
    visitor clicking through the wizard. Must be called with the request's
    own env: theme installation asserts on it. Best effort: any failure
    leaves the plain default site, which still works."""
    website = _installed_website(env)
    if not website or website.configurator_done:
        return
    try:
        env["website"].with_context(website_id=website.id).configurator_apply(
            theme_name=_pick_theme(selected),
            industry_id=0,
            industry_name=website.company_id.name or "",
            website_purpose="sell" if "app_website_sale" in selected else "",
            skip_ai=True,
        )
        cr.commit()
    except Exception:
        _logger.exception("local_demo: auto configurator failed")
        try:
            cr.rollback()
            website = _installed_website(env)
            if website:
                website.configurator_done = True
                cr.commit()
        except Exception:
            _logger.exception("local_demo: configurator fallback failed")
    _personalize_website(env, prompt, selected)
    try:
        cr.commit()
    except Exception:
        _logger.exception("local_demo: personalize commit failed")


def _auto_enter(dbname, apps, auto="", prompt=""):
    """Open a trial for the person who just created it (valid one-time key
    already checked by the caller): authenticate as the trial admin and go
    straight to the first screen, like odoo.com does. AI Builder trials
    (auto=1) go through /demo/configure first, which generates the website
    inside a real request, then lands on the finished site."""
    registry = odoo.modules.registry.Registry(dbname)
    with registry.cursor() as cr:
        env = api.Environment(cr, None, {})
        credential = {"login": "admin", "password": "admin", "type": "password"}
        from odoo.http.session import authenticate, save_session

        authenticate(request.session, env, credential)
        save_session(request, env)
        request.session.db = dbname
        env = api.Environment(cr, request.session.uid, env.context)
        selected = [a.strip() for a in (apps or "").split(",") if a.strip()]
        website_selected = not selected or any(a in WEBSITE_APP_KEYS for a in selected)
        if auto == "1" and website_selected and _installed_website(env):
            from urllib.parse import quote

            landing = "/demo/configure?apps=" + quote(apps or "", safe="")
            if prompt:
                landing += "&prompt=" + quote(prompt, safe="")
        else:
            landing = _landing_url(env, selected)
    return request.redirect(landing)


_TAKEN_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Odoo</title>
<style>
body{{margin:0;font-family:-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;background:#f8f9fa;color:#202325;display:flex;align-items:center;justify-content:center;min-height:100vh}}
.card{{background:#fff;border:1px solid #dee2e6;border-radius:6px;padding:48px 56px;max-width:520px;text-align:center;box-shadow:0 2px 4px rgba(0,0,0,.04)}}
h1{{font-size:24px;font-weight:500;margin:0 0 12px}}
p{{font-size:15px;color:#6c757d;margin:0 0 24px}}
a{{color:#714B67;text-decoration:none;font-weight:500}}
a:hover{{text-decoration:underline}}
</style></head><body><div class="card">
<h1>Unavailable domain name</h1>
<p>The domain <b>{domain}</b> is already used by another trial. Please choose another one.</p>
<a href="http://127.0.0.1:8069/trial">&larr; Back to the trial page</a>
</div></body></html>"""


def _taken_domain_page(domain):
    """odoo.com answers a taken-domain submit-trial with an error page
    instead of entering somebody else's database."""
    html = _TAKEN_PAGE.format(domain=domain)
    return request.make_response(html, headers=[("Content-Type", "text/html")], status=400)


class LocalDemoSession(Session):
    """Allow GET logout (Odoo 20 only accepts POST by default) so the
    demo site's sign-out links work and protected pages redirect to login."""

    @http.route(
        "/web/session/logout",
        type="http",
        auth="public",
        methods=["GET", "POST"],
        readonly=True,
        csrf=False,
        sitemap=False,
    )
    def logout(self, redirect="/"):
        clear_session(request.session, keep_db=True)
        return request.redirect(redirect or "/", 303)


class LocalDemoLogin(AuthSignupHome):
    """odoo.com login and signup layouts for every database on this demo site.

    Overrides web_login/web_auth_signup: the auth pages are the same saved
    odoo.com pages the main mirror uses, on the happy path AND on failed
    attempts (wrong password, already registered email, ...), which the
    standard controllers would otherwise re-render with the plain backend
    templates.
    """

    # Keep website=True/auth="public": the website module extends web_login
    # with exactly these, and overriding auth here would break its
    # pre-dispatch (public env user is required).
    @http.route(website=True, auth="public", sitemap=False)
    def web_login(self, redirect=None, **kw):
        if kw.get("native") or request.httprequest.args.get("native"):
            return super().web_login(redirect=redirect, **kw)
        if not request.db:
            # Fresh browser on <trial>.localhost: the host matches two
            # databases in the dbfilter, so routing picked none. Bind the
            # session to the trial and retry; the redirect lands on a
            # request that knows its database (this grants no access).
            host = request.httprequest.host.partition(":")[0]
            dbname = host.partition(".")[0]
            if dbname and dbname != host and _db_exists(dbname):
                request.session.db = dbname
                return request.redirect(request.httprequest.full_path, code=303)
            return super().web_login(redirect=redirect, **kw)
        if request.session.uid:
            return super().web_login(redirect=redirect, **kw)
        if request.httprequest.method == "GET":
            styled = _styled_login_response(redirect or "")
            return styled if styled is not None else super().web_login(redirect=redirect, **kw)
        # POST: authenticate with the standard logic. A failed attempt comes
        # back as the plain 'web.login' template — swap it for the styled
        # page carrying an error banner.
        response = super().web_login(redirect=redirect, **kw)
        if getattr(response, "template", None) == "web.login":
            styled = _styled_login_response(redirect or "", error=True)
            if styled is not None:
                return styled
        return response

    @http.route(website=True, auth="public", sitemap=False)
    def web_auth_signup(self, redirect=None, **kw):
        if kw.get("native") or request.httprequest.args.get("native"):
            return super().web_auth_signup(redirect=redirect, **kw)
        if request.httprequest.method == "GET":
            styled = _styled_signup_response()
            return styled if styled is not None else super().web_auth_signup(redirect=redirect, **kw)
        response = super().web_auth_signup(redirect=redirect, **kw)
        if getattr(response, "template", None) == "auth_signup.signup":
            error = ((getattr(response, "qcontext", None) or {}).get("error")) or ""
            styled = _styled_signup_response(error=error)
            if styled is not None:
                return styled
        return response


# The demo site reuses the mirror's saved odoo.com login page, so a trial
# database's sign-in looks exactly like the main site's (and like odoo.com).
_ODOO_COM_LOGIN_PAGE = (
    Path(__file__).resolve().parent.parent.parent
    / "odoo_com_my" / "data" / "mirror_cache"
    / hashlib.sha256(b"/web/login").hexdigest()
)

_NAV_HIDE_CSS = "<style>header,nav,.o_main_nav,.navbar,.o_header{display:none!important}</style>"

_LOGIN_BUTTON_GUARD = """<script>
(function () {
  function enable() {
    var form = document.querySelector("form.oe_login_form");
    if (!form) return;
    form.classList.remove("d-none", "o_odoo_enterprise_sign");
    form.removeAttribute("data-captcha");
    var btn = form.querySelector('button[type="submit"]');
    if (!btn) return;
    btn.disabled = false;
    btn.removeAttribute("disabled");
    btn.classList.remove("disabled", "o_btn_loading");
  }
  enable();
  document.addEventListener("DOMContentLoaded", enable);
  window.addEventListener("load", enable);
  setTimeout(enable, 50);
  setTimeout(enable, 500);
})();
</script>
"""


def _inject_login_csrf(body: bytes, token: str) -> bytes:
    """Replace odoo.com's cached CSRF token with this visitor's session token."""
    if not token or b"csrf_token" not in body:
        return body
    text = body.decode("utf-8", errors="replace")

    def repl_input(match):
        tag = match.group(0)
        if not re.search(r"""name=["']csrf_token["']""", tag):
            return tag
        if re.search(r"""value=["']""", tag):
            return re.sub(
                r"""(value=["'])[^"']*(["'])""",
                rf"\g<1>{token}\2",
                tag,
                count=1,
            )
        return tag

    text = re.sub(r"<input\b[^>]*>", repl_input, text, flags=re.IGNORECASE)
    text = re.sub(r'(csrf_token\s*:\s*")[^"]*(")', rf"\g<1>{token}\2", text)
    return text.encode("utf-8")


def _prepare_login_page(body: bytes, redirect: str = "") -> bytes:
    """Keep the odoo.com login layout and let Sign in post to this server."""
    text = body.decode("utf-8", errors="replace")
    text = text.replace(
        'class="oe_login_form d-none o_odoo_enterprise_sign"',
        'class="oe_login_form"',
        1,
    )
    text = text.replace(' data-captcha="login"', "", 1)
    text = text.replace('<owl-component name="web.user_switch"></owl-component>', "", 1)
    text = text.replace('"quick_login": true', '"quick_login": false', 1)
    text = text.replace('"is_public": false', '"is_public": true', 1)
    if redirect.startswith("/") and not redirect.startswith("//"):
        safe = redirect.replace('"', "")
        text = text.replace(
            '<input type="hidden" name="redirect"/>',
            f'<input type="hidden" name="redirect" value="{safe}"/>',
            1,
        )
    text = text.replace("</body>", _LOGIN_BUTTON_GUARD + "</body>", 1)
    return text.encode("utf-8")


def _strip_login_header(body: bytes) -> bytes:
    """Drop odoo.com's site header from the auth page."""
    text = body.decode("utf-8", errors="replace")
    text = re.sub(r"<header\b[^>]*>.*?</header>", "", text, flags=re.S | re.I)
    text = re.sub(r"<nav\b[^>]*>.*?</nav>", "", text, flags=re.S | re.I)
    if "</head>" in text:
        text = text.replace("</head>", _NAV_HIDE_CSS + "</head>", 1)
    else:
        text = _NAV_HIDE_CSS + text
    return text.encode("utf-8")


_LOGIN_ERROR_ALERT = (
    '<div class="alert alert-danger clearfix text-center" role="alert" '
    'style="margin: 0 auto 16px; max-width: 400px;">'
    "Wrong login or password. Please try again.</div>"
)


def _inject_login_error(body: bytes) -> bytes:
    """Show a failed sign-in on the styled page, the way odoo.com does."""
    text = body.decode("utf-8", errors="replace")
    return re.sub(
        r'(<form\b[^>]*class="oe_login_form"[^>]*>)',
        r"\1" + _LOGIN_ERROR_ALERT,
        text,
        count=1,
    ).encode("utf-8")


def _styled_login_response(redirect="", error=False):
    """The saved odoo.com login page, ready to sign in on this database.

    Returns None when the captured page is unavailable (fall back to the
    standard template in that case).
    """
    try:
        body = _ODOO_COM_LOGIN_PAGE.read_bytes()
    except OSError:
        return None
    body = _inject_login_csrf(body, request.csrf_token())
    body = _prepare_login_page(body, redirect or "")
    if error:
        body = _inject_login_error(body)
    body = _strip_login_header(body)
    return request.make_response(
        body,
        headers=[
            ("Content-Type", "text/html; charset=utf-8"),
            ("X-Odoo-Mirror", "odoo.com-login"),
            ("Cache-Control", "no-store"),
        ],
    )


# --- odoo.com-style signup on the demo site --------------------------------

# Same source as the main mirror: its saved odoo.com signup page and the
# fetcher's HTML rewriter. The fetcher is loaded by file path because
# importing odoo_com_my's package pulls in enterprise-only modules.
_ODOO_COM_SIGNUP_PAGE = (
    Path(__file__).resolve().parent.parent.parent
    / "odoo_com_my" / "data" / "signup_page.html"
)


def _load_mirror_fetcher():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "odoo_com_my_fetcher",
        Path(__file__).resolve().parent.parent.parent
        / "odoo_com_my" / "mirror" / "fetcher.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CAPTCHA_REMOTE_SCRIPT_RE = re.compile(
    r'<script[^>]+src="https://challenges\.cloudflare\.com/[^"]*"[^>]*>\s*</script>',
    re.I,
)
_CAPTCHA_WIDGET_RE = re.compile(
    r'<div[^>]+class="[^"]*(?:cf-turnstile|g-recaptcha)[^"]*"[^>]*>\s*</div>',
    re.I,
)
_CAPTCHA_INPUT_RE = re.compile(r'<input[^>]+name="turnstile_captcha"[^>]*>', re.I)

# odoo.com's signup page has a single password box; its scripts copy the
# value into the confirm_password field auth_signup validates.
_SIGNUP_CONFIRM_INPUT = '<input type="hidden" name="confirm_password"/>'

_SIGNUP_BUTTON_GUARD = """<script>
document.addEventListener('DOMContentLoaded', function () {
  var form = document.querySelector('form.oe_signup_form') || document.querySelector('form');
  if (!form) return;
  form.setAttribute('action', '/web/signup');
  form.removeAttribute('data-captcha');
  var btn = form.querySelector('button[type="submit"]');
  if (!btn) return;
  // odoo.com's own click handler calls Cloudflare Turnstile, which cannot
  // run on this local mirror; a fresh button drops that dead handler.
  var fresh = btn.cloneNode(true);
  btn.parentNode.replaceChild(fresh, btn);
  fresh.addEventListener('click', function (ev) {
    ev.preventDefault();
    var pw = form.querySelector('input[name="password"]');
    var cpw = form.querySelector('input[name="confirm_password"]');
    if (pw && cpw) { cpw.value = pw.value; }
    form.submit();
  });
});
</script>
"""


def _signup_error_alert(message):
    escaped = (
        str(message)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    return (
        '<div class="alert alert-danger clearfix text-center" role="alert" '
        'style="margin: 0 auto 16px; max-width: 400px;">'
        + escaped
        + "</div>"
    )


def _styled_signup_response(error=""):
    """The main mirror's saved odoo.com signup page, posting to this DB."""
    try:
        fetcher = _load_mirror_fetcher()
        body = _ODOO_COM_SIGNUP_PAGE.read_bytes()
        body = fetcher.rewrite_html(body, request.httprequest.url_root)
        body = _inject_login_csrf(body, request.csrf_token())
        text = body.decode("utf-8", errors="replace")
        text = _CAPTCHA_REMOTE_SCRIPT_RE.sub("", text)
        text = _CAPTCHA_WIDGET_RE.sub("", text)
        text = _CAPTCHA_INPUT_RE.sub("", text)
        text = re.sub(r' data-captcha="(signup|login)"', "", text)
        text = re.sub(r"<header\b[^>]*>.*?</header>", "", text, flags=re.S | re.I)
        text = re.sub(r"<nav\b[^>]*>.*?</nav>", "", text, flags=re.S | re.I)
        if "</head>" in text:
            text = text.replace("</head>", _NAV_HIDE_CSS + "</head>", 1)
        else:
            text = _NAV_HIDE_CSS + text
        text = re.sub(
            r'(<input\b[^>]*name="password"[^>]*>)',
            r"\1" + _SIGNUP_CONFIRM_INPUT,
            text,
            count=1,
        )
        if error:
            text = re.sub(
                r'(<form\b[^>]*class="[^"]*oe_signup_form[^"]*"[^>]*>)',
                r"\1" + _signup_error_alert(error),
                text,
                count=1,
            )
        text = text.replace("</body>", _SIGNUP_BUTTON_GUARD + "</body>", 1)
        body = text.encode("utf-8")
    except Exception:
        _logger.exception("local_demo: styled signup page failed")
        return None
    return request.make_response(
        body,
        headers=[
            ("Content-Type", "text/html; charset=utf-8"),
            ("X-Odoo-Mirror", "odoo.com-signup"),
            ("Cache-Control", "no-store"),
        ],
    )


class LocalDemo(http.Controller):
    """Trial entry points used by the local odoo.com mirror.

    /demo/go    entry from the trial page: creates a fresh database for
                the picked domain (like odoo.com's SaaS) while showing a
                progress page, then hands over to /demo/enter.
    /demo/enter sends the visitor to the trial database's login page
                (admin / admin), landing on the configurator or the
                selected app's home screen after login.
    /demo/start legacy direct entry into the shared demo database.
    """

    @http.route("/demo/go", type="http", auth="none", csrf=False, sitemap=False)
    def go(self, domain="", apps="", name="", company="", email="", auto="",
           prompt="", **kw):
        if not _is_local():
            return request.not_found()
        domain = (domain or "").strip().lower()
        if not domain or not odoo.modules.db.DB_NAME_RE.fullmatch(domain):
            domain = re.sub(r"[^a-z0-9-]+", "-", (company or "my-website").lower()).strip("-") or "my-website"
        if domain in _RESERVED_DB_NAMES:
            return request.not_found()
        dbname = domain
        if _db_exists(dbname):
            # Like odoo.com's submit-trial: a domain already claimed by
            # someone else's trial cannot be taken. Re-entering your own
            # trial with the same email is allowed.
            _, owner, _apps, _key = registry_entry(dbname)
            if owner and (email or "").strip().lower() != owner:
                return _taken_domain_page(domain)
            _TRIAL_BUILDS.setdefault(dbname, {"status": "ready"})
        # A failed attempt must not be permanent: odoo.com lets the visitor
        # retry (e.g. after a transient error), so drop stale error states.
        prev = _TRIAL_BUILDS.get(dbname)
        if prev and prev.get("status") == "error":
            _TRIAL_BUILDS.pop(dbname, None)
        if dbname not in _TRIAL_BUILDS:
            enter_key = secrets.token_urlsafe(24)
            _TRIAL_BUILDS[dbname] = {"status": "creating", "enter_key": enter_key}
            wanted = _wanted_modules(apps) or {"website"}
            threading.Thread(
                target=_build_trial_db,
                args=(dbname, wanted, name, company, email, apps, auto == "1"),
                daemon=True,
            ).start()
        else:
            enter_key = _TRIAL_BUILDS[dbname].get("enter_key") or ""
            if not enter_key:
                _, _, _, enter_key = registry_entry(dbname)
            if not enter_key:
                enter_key = secrets.token_urlsafe(24)
                update_trial_enter_key(dbname, enter_key)
            _TRIAL_BUILDS[dbname]["enter_key"] = enter_key
        status_url = "/demo/status?" + urlencode({"domain": domain})
        enter_params = {
            "domain": domain,
            "apps": apps,
            "name": name,
            "company": company,
            "key": enter_key,
        }
        if auto:
            enter_params["auto"] = auto
        if prompt:
            enter_params["prompt"] = prompt
        enter_url = "/demo/enter?" + urlencode(enter_params)
        import json as _json

        page = _PROGRESS_PAGE.replace("__STATUS_URL__", _json.dumps(status_url))
        page = page.replace("__ENTER_URL__", _json.dumps(enter_url))
        page = page.replace(
            "__APPS_JSON__", _json.dumps(_trial_app_titles(apps))
        )
        return request.make_response(page, headers=[("Content-Type", "text/html")])

    @http.route("/demo/configure", type="http", auth="user", website=True,
                multilang=False, sitemap=False)
    def configure(self, apps="", prompt="", **kw):
        """First entry of an AI Builder trial: show a live progress page
        while /demo/configure/run generates the website in the background,
        then land on the first business app that was built (CRM, POS, ...)
        so every chosen service is visibly there; website-only trials land
        on the generated site."""
        if not _is_local():
            return request.not_found()
        from urllib.parse import quote

        run_url = "/demo/configure/run?apps=" + quote(apps or "", safe="")
        if prompt:
            run_url += "&prompt=" + quote(prompt, safe="")
        selected = [a.strip() for a in (apps or "").split(",") if a.strip()]
        non_website = [a for a in selected if a not in WEBSITE_APP_KEYS]
        next_url = "/"
        if non_website:
            next_url = _app_home_url(request.env, non_website) or "/"
        page = _CONFIGURE_PAGE.replace("__RUN_URL__", json.dumps(run_url))
        page = page.replace("__NEXT_URL__", json.dumps(next_url))
        return request.make_response(
            page, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/demo/configure/run", type="http", auth="user", website=True,
                multilang=False, sitemap=False, csrf=False, methods=["POST", "GET"])
    def configure_run(self, apps="", prompt="", **kw):
        """Generate the website (theme, homepage snippets, menus) exactly
        like the configurator wizard would. Runs as a real authenticated
        request because theme installation requires the request's env."""
        if not _is_local():
            return request.not_found()
        selected = [a.strip() for a in (apps or "").split(",") if a.strip()]
        _auto_configure_website(request.env, request.env.cr, selected, prompt=prompt)
        return request.make_json_response({"ok": True})

    @http.route("/demo/status", type="http", auth="none", csrf=False, sitemap=False)
    def status(self, domain="", **kw):
        if not _is_local():
            return request.not_found()
        dbname = (domain or "").strip().lower()
        state = _TRIAL_BUILDS.get(dbname)
        if not state:
            state = {"status": "ready" if _db_exists(dbname) else "unknown"}
        return request.make_json_response(state)

    @http.route("/demo/backend/<string:dbname>", type="http", auth="none", csrf=False, sitemap=False)
    def backend(self, dbname, **kw):
        """Sign into any local database and open its backend (no password)."""
        if not _is_local() or dbname not in odoo.modules.db.list_dbs(force=True):
            return request.not_found()
        registry = odoo.modules.registry.Registry(dbname)
        with registry.cursor() as cr:
            env = api.Environment(cr, None, {})
            authenticate(request.session, env, {
                "login": "admin", "password": "admin", "type": "password",
            })
            save_session(request, env)
            request.session.db = dbname
        return request.redirect(
            f"http://127.0.0.1:8070/odoo?db={dbname}", local=False
        )

    @http.route("/demo/enter", type="http", auth="none", csrf=False, sitemap=False)
    def enter(self, domain="", apps="", key="", auto="", prompt="", **kw):
        if not _is_local():
            return request.not_found()
        domain = (domain or "").strip().lower()
        dbname = domain
        if not _db_exists(dbname):
            return request.redirect(f"/demo/go?{request.httprequest.query_string.decode()}")
        # The trial creator arrives with the one-time key that rode along
        # the creation flow; open the database for them directly, exactly
        # like odoo.com auto-enters the person who just created a trial.
        # Everyone else (no key, wrong key) gets the login page.
        key = (key or "").strip()
        _, _owner, _apps, saved_key = registry_entry(dbname)
        if key and saved_key and hmac.compare_digest(key, saved_key):
            request.session.db = dbname
            return _auto_enter(dbname, apps, auto=auto, prompt=prompt)
        # Bind the anonymous session to this database so the login page and
        # everything after it routes here (two DBs match the trial host's
        # dbfilter, so monodb cannot pick one). This grants no access:
        # logging in still requires the admin credentials.
        request.session.db = dbname
        return _login_and_redirect(dbname, apps)

    @http.route("/demo/drop", type="http", auth="none", csrf=False, sitemap=False)
    def drop(self, domain="", **kw):
        """Drop one of the local trial databases (the Delete action of the
        My Databases gear menu). Localhost only, like /demo/dbs."""
        if not _is_local():
            return request.not_found()
        dbname = (domain or "").strip().lower()
        if not dbname or dbname in _RESERVED_DB_NAMES:
            return request.not_found()
        from odoo.addons.local_demo.models.trial_cleanup import (
            _load_registry,
            _save_registry,
        )
        from odoo.tools import config as _conf

        _logger.info("local_demo: dropping trial database %s on request", dbname)
        try:
            # DROP DATABASE cannot run inside the transaction Odoo's sql_db
            # cursors use, so take a raw autocommit connection (same as
            # _clone_from_template).
            import psycopg2
            from odoo.tools import config as _pgconf

            conn = psycopg2.connect(
                host=_pgconf["db_host"] or "127.0.0.1",
                port=_pgconf["db_port"] or 5432,
                user=_pgconf["db_user"] or "odoo",
                password=_pgconf["db_password"] or "1234",
                dbname="postgres",
            )
            conn.autocommit = True
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT pg_terminate_backend(pid, 0) FROM pg_stat_activity "
                    "WHERE datname = %s",
                    (dbname,),
                )
            except Exception:
                # No permission to signal backends (non-superuser); the
                # DROP below still works once the sessions time out.
                pass
            cur.execute(f'DROP DATABASE IF EXISTS "{dbname}"')
            conn.close()
        except Exception:
            _logger.exception("local_demo: failed to drop %s", dbname)
        _TRIAL_BUILDS.pop(dbname, None)
        data = _load_registry()
        if dbname in data:
            del data[dbname]
            _save_registry(data)
        import os
        import shutil

        shutil.rmtree(
            os.path.join(_conf["data_dir"], "filestore", dbname),
            ignore_errors=True,
        )
        return request.redirect("http://127.0.0.1:8069/my/databases", local=False)

    @http.route("/demo/dbs", type="http", auth="none", csrf=False, sitemap=False)
    def dbs(self, **kw):
        """Local overview of all trial databases with their subdomain links,
        creation and expiry dates (the /web/database manager stays disabled,
        like on odoo.com's SaaS workers)."""
        if not _is_local():
            return request.not_found()
        from odoo.addons.local_demo.models.trial_cleanup import (
            TRIAL_TTL_DAYS,
            _load_registry,
        )
        from datetime import datetime, timedelta
        from html import escape

        registry = _load_registry()
        rows = []
        for dbname in sorted(odoo.modules.db.list_dbs(force=True)):
            created = registry.get(dbname, "")
            if isinstance(created, dict):
                created = created.get("created", "")
            if created:
                try:
                    created_dt = datetime.fromisoformat(created)
                    created = created_dt.strftime("%Y-%m-%d %H:%M")
                    expires = (created_dt + timedelta(days=TRIAL_TTL_DAYS)).strftime("%Y-%m-%d")
                except (TypeError, ValueError):
                    expires = "-"
                kind = "trial"
            else:
                expires = "-"
                kind = "system" if dbname in _RESERVED_DB_NAMES or dbname == LEGACY_DB else "other"
            link = f"http://{dbname}.localhost:8070/demo/enter?domain={dbname}" if kind == "trial" else ""
            rows.append(
                f"<tr><td>{escape(dbname)}</td><td>{kind}</td>"
                f"<td>{escape(created) or '-'}</td><td>{expires}</td>"
                f"<td>{f'<a href={link}>{link}</a>' if link else ''}</td></tr>"
            )
        page = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"/><title>Local trial databases</title>
<style>
 body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif; margin: 3rem auto; max-width: 900px; color: #212529; }}
 h1 {{ color: #714B67; font-size: 1.5rem; }}
 table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
 td, th {{ border: 1px solid #dee2e6; padding: .5rem .75rem; text-align: left; font-size: .95rem; }}
 th {{ background: #f1f0f4; }}
 .note {{ color: #6c757d; margin-top: 1rem; font-size: .9rem; }}
</style></head><body>
<h1>Local trial databases</h1>
<p>Trials expire after {TRIAL_TTL_DAYS} days, like odoo.com. Login on every trial: <b>admin / admin</b>.</p>
<table><tr><th>Database</th><th>Type</th><th>Created</th><th>Expires</th><th>Open</th></tr>
{''.join(rows)}
</table>
<p class="note">Start a new trial from <a href="http://127.0.0.1:8069/trial">127.0.0.1:8069/trial</a>.
Each trial opens on its own subdomain, like &lt;company&gt;.odoo.com.</p>
</body></html>"""
        return request.make_response(page, headers=[("Content-Type", "text/html")])

    @http.route(
        "/demo/start",
        type="http",
        auth="none",
        csrf=False,
        sitemap=False,
        methods=["GET", "POST"],
    )
    def start(self, apps="", name="", company="", email="", **kw):
        """Legacy entry: shared demo database, no per-trial creation."""
        if not _is_local():
            return request.not_found()
        wanted = _wanted_modules(apps)
        if wanted:
            _install_modules_blocking(LEGACY_DB, wanted)
        _post_setup(LEGACY_DB, name=name, company=company, email=email)
        return _login_and_redirect(LEGACY_DB, apps)


class LocalDemoWebsite(Website):
    """Send eCommerce trials to the shop page when the builder first opens.

    The website configurator always redirects to /website/lang/default?r=/
    before showing the builder; when the configurator just ran on a website
    with eCommerce installed, local_demo's configurator_apply stashes the
    shop landing in the session and it is honoured here, once.
    """

    @http.route()
    def change_lang(self, lang, r="/", **kwargs):
        landing = request.session.get("local_demo_landing")
        if landing:
            request.session["local_demo_landing"] = None
            if lang == "default" and r in ("/", ""):
                r = landing
        return super().change_lang(lang=lang, r=r, **kwargs)


from odoo.addons.web.controllers.database import Database as _WebDatabase


class LocalDemoDatabase(_WebDatabase):
    """odoo.com has no database selector page: send visitors to the trial
    flow instead of the raw DB list."""

    @http.route("/web/database/selector", type="http", auth="none", csrf=False, sitemap=False)
    def selector(self, **kw):
        return request.redirect("http://127.0.0.1:8069/trial", local=False)

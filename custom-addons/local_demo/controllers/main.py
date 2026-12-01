import hashlib
import hmac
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
from odoo.http.session import logout as clear_session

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
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0;
    font-family: "Montserrat", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: #fff;
    color: #212529;
    display: flex; align-items: center; justify-content: center;
  }
  .wrap { text-align: center; padding: 2rem; max-width: 560px; width: 100%; }
  /* Odoo logo lockup: the four brand dots + wordmark */
  .logo { display: flex; align-items: center; justify-content: center; gap: 14px; margin-bottom: 3rem; }
  .dots { display: flex; gap: 10px; }
  .dots span {
    width: 22px; height: 22px; border-radius: 6px;
    animation: wave 1.2s ease-in-out infinite;
  }
  .dots span:nth-child(1) { background: #a24689; animation-delay: 0s; }
  .dots span:nth-child(2) { background: #d13f64; animation-delay: .1s; }
  .dots span:nth-child(3) { background: #f1662f; animation-delay: .2s; }
  .dots span:nth-child(4) { background: #f8a633; animation-delay: .3s; }
  @keyframes wave {
    0%, 100% { transform: translateY(0); }
    40%      { transform: translateY(-12px); }
    70%      { transform: translateY(2px); }
  }
  .wordmark { font-size: 2.4rem; font-weight: 700; color: #714B67; letter-spacing: -1.5px; }
  h1 { font-size: 1.5rem; font-weight: 600; margin: 0 0 .5rem; min-height: 2.2rem; transition: opacity .35s ease; color: #212529; }
  p.sub { color: #6c757d; margin: 0 0 2.2rem; font-size: .95rem; }
  .bar {
    height: 5px; width: 320px; max-width: 80vw; margin: 0 auto;
    background: #ece5ea; border-radius: 999px; overflow: hidden; position: relative;
  }
  .bar::after {
    content: ""; position: absolute; inset: 0; width: 40%; border-radius: 999px;
    background: linear-gradient(90deg, #714B67, #a24689, #d13f64);
    animation: slide 1.3s ease-in-out infinite;
  }
  @keyframes slide {
    0%   { left: -40%; }
    100% { left: 100%; }
  }
  .fade { opacity: 0; }
  .err { color: #dc3545; }
  .retry {
    display: inline-block; margin-top: 1.4rem; color: #fff;
    background: #714B67; padding: .55rem 1.6rem; border-radius: 6px;
    text-decoration: none; font-weight: 600; font-size: .9rem;
  }
  .retry:hover { background: #5d3a52; }
</style>
</head>
<body>
  <div class="wrap" id="wrap">
    <div class="logo" id="logo">
      <div class="dots"><span></span><span></span><span></span><span></span></div>
      <div class="wordmark">odoo</div>
    </div>
    <h1 id="title">Creating your database&hellip;</h1>
    <p class="sub" id="sub">This will only take a few seconds</p>
    <div class="bar" id="bar"></div>
  </div>
<script>
  var statusUrl = __STATUS_URL__;
  var enterUrl = __ENTER_URL__;
  var title = document.getElementById("title");
  var steps = [
    "Creating your database…",
    "Installing your apps…",
    "Setting up your workspace…",
    "Almost there…"
  ];
  var step = 0;
  var stepTimer = setInterval(function () {
    step = (step + 1) % steps.length;
    title.classList.add("fade");
    setTimeout(function () {
      title.textContent = steps[step];
      title.classList.remove("fade");
    }, 350);
  }, 2600);
  async function poll() {
    try {
      var resp = await fetch(statusUrl, {headers: {"Accept": "application/json"}});
      var data = await resp.json();
      if (data.status === "ready") {
        clearInterval(stepTimer);
        title.textContent = "Your database is ready!";
        document.getElementById("sub").textContent = "Taking you there now…";
        setTimeout(function () { window.location = enterUrl; }, 500);
        return;
      }
      if (data.status === "error") {
        clearInterval(stepTimer);
        document.getElementById("logo").style.display = "none";
        document.getElementById("bar").style.display = "none";
        title.textContent = "Something went wrong";
        var sub = document.getElementById("sub");
        sub.textContent = data.error || "The database could not be created.";
        sub.className = "sub err";
        var a = document.createElement("a");
        a.className = "retry";
        a.href = "#";
        a.textContent = "Try again";
        a.onclick = function () { window.location.reload(); return false; };
        document.getElementById("wrap").appendChild(a);
        return;
      }
    } catch (e) { /* keep polling */ }
    setTimeout(poll, 800);
  }
  poll();
</script>
</body>
</html>
"""


def _is_local():
    return request.httprequest.remote_addr in _LOCAL_ADDRS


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


def _post_setup(dbname, name="", company="", email=""):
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
    """Copy the ready-made trial template at PostgreSQL speed."""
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


def _build_trial_db(dbname, wanted, name, company, email, apps=""):
    state = _TRIAL_BUILDS[dbname]
    try:
        if TEMPLATE_DB in odoo.modules.db.list_dbs(force=True):
            _logger.info("local_demo: cloning %s from %s", dbname, TEMPLATE_DB)
            _clone_from_template(dbname)
        else:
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
            if "website" in wanted:
                wanted.add("local_demo")
            if "website_sale" in wanted:
                wanted.add("payment_demo")
            _install_modules_blocking(dbname, wanted)
        _ensure_localhost_alias(dbname)
        record_trial_creation(dbname, email, apps, enter_key=state.get("enter_key", ""))
        _post_setup(dbname, name=name, company=company, email=email)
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


def _auto_enter(dbname, apps):
    """Open a trial for the person who just created it (valid one-time key
    already checked by the caller): authenticate as the trial admin and go
    straight to the first screen, like odoo.com does."""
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
    def go(self, domain="", apps="", name="", company="", email="", **kw):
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
                args=(dbname, wanted, name, company, email, apps),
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
        enter_url = "/demo/enter?" + urlencode(
            {
                "domain": domain,
                "apps": apps,
                "name": name,
                "company": company,
                "key": enter_key,
            }
        )
        import json as _json

        page = _PROGRESS_PAGE.replace("__STATUS_URL__", _json.dumps(status_url))
        page = page.replace("__ENTER_URL__", _json.dumps(enter_url))
        return request.make_response(page, headers=[("Content-Type", "text/html")])

    @http.route("/demo/status", type="http", auth="none", csrf=False, sitemap=False)
    def status(self, domain="", **kw):
        if not _is_local():
            return request.not_found()
        dbname = (domain or "").strip().lower()
        state = _TRIAL_BUILDS.get(dbname)
        if not state:
            state = {"status": "ready" if _db_exists(dbname) else "unknown"}
        return request.make_json_response(state)

    @http.route("/demo/enter", type="http", auth="none", csrf=False, sitemap=False)
    def enter(self, domain="", apps="", key="", **kw):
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
            return _auto_enter(dbname, apps)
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

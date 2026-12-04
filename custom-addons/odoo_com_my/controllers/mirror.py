import json
import re
import urllib.error

from odoo import http
from odoo.http import request

from odoo.addons.account.controllers.terms import TermsController
from odoo.addons.odoo_com_my.mirror.fetcher import (
    _ODOO_ORIGIN,
    UpstreamRedirect,
    _inject_livechat_shim,
    get_mirror_page,
    inject_local_csrf,
    localize_trial_page,
    mirror_path_allowed,
    reflect_local_login,
    mirror_route_paths,
    show_local_user,
)

# Each trial lives on its own subdomain, like odoo.com's <db>.odoo.com.
_DEMO_URL_DEFAULT = "http://{domain}.localhost:8070/demo/go"


def _demo_url(domain: str) -> str:
    demo_url = request.env["ir.config_parameter"].sudo().get_str(
        "odoo_com_my.demo_url", _DEMO_URL_DEFAULT
    )
    if "{domain}" in demo_url:
        if domain:
            demo_url = demo_url.replace("{domain}", domain)
        else:
            demo_url = "http://127.0.0.1:8070/demo/go"
    return demo_url


def demo_ready_response():
    """Send trial signups straight into the local demo's website builder.

    The theme, website purpose and apps picked on the trial page ride along
    so the demo instance can be pre-configured before the builder opens.
    """
    from urllib.parse import urlencode

    form = request.httprequest.form
    params = {}
    theme = form.get("trial_theme", "")
    purpose = form.get("trial_purpose", "")
    apps = sorted(k for k in form.keys() if k.startswith("app_"))
    if theme:
        params["theme"] = theme
    if purpose:
        params["purpose"] = purpose
    if apps:
        params["apps"] = ",".join(apps)
    # Like odoo.com, the trial instance takes the identity from the signup
    # form: the user name, the company/website name and the email.
    for src_key, dst_key in (("username", "name"), ("company_name", "company"), ("email", "email")):
        value = (form.get(src_key) or "").strip()
        if value:
            params[dst_key] = value
    # odoo.com ties a trial to the signed-in account: whoever is logged in
    # here owns the trial, whatever the form's email field says.
    user = request.env.user
    if user and not user._is_public():
        owner = (user.email or user.login or "").strip().lower()
        if owner:
            params["email"] = owner
    domain = (form.get("db_name") or "").strip().lower()
    if domain:
        params["domain"] = domain
    demo_url = _demo_url(domain)
    if params:
        demo_url = f"{demo_url}?{urlencode(params)}"
    return request.redirect(demo_url, local=False)


def is_trial_path(path: str) -> bool:
    return path.rstrip("/").endswith("/trial")


import re as _re
from urllib.parse import quote as _quote

# odoo.com's CSS bundles reference every static asset (logos, theme images,
# html_editor shapes, web/fonts, openerp_website graphics, ...) with
# root-relative URLs.  Left untouched they resolve against this host and 404,
# so rewrite all of them through the CDN proxy.  Exclude protocol-relative
# (//host/...) URLs, which already point at a host.
_CSS_URL_RE = _re.compile(rb"url\(([\x27\"]?)(/(?!/)[^)\x27\"]+)\1\)")


def _rewrite_css_urls(body: bytes) -> bytes:
    """Fonts/icons inside proxied CSS use root-relative URLs that would hit
    the local Odoo asset controller; point them at the CDN proxy instead."""
    base = request.httprequest.url_root.rstrip("/").encode()

    def _sub(match):
        quote_char, path = match.group(1), match.group(2)
        upstream = b"https://odoocdn.com" + path
        proxy = base + b"/mirror-asset?u=" + _quote(upstream).encode()
        return b"url(" + quote_char + proxy + quote_char + b")"

    return _CSS_URL_RE.sub(_sub, body)


class OdooComTerms(TermsController):
    """odoo.com legal terms, instead of the empty local invoice-terms page."""

    @http.route("/terms", type="http", auth="public", website=True, sitemap=False, multilang=False)
    def terms_conditions(self, **kwargs):
        path = request.httprequest.path
        query = request.httprequest.query_string.decode()
        return OdooComMirror()._mirror_response(path, query)


class OdooComMirror(http.Controller):
    @http.route("/odoo_com_home", type="http", auth="public", website=True, sitemap=False, multilang=False)
    def odoo_com_home(self, **kwargs):
        return self._mirror_response("/", request.httprequest.query_string.decode())

    @http.route(
        mirror_route_paths(),
        type="http",
        auth="public",
        website=True,
        sitemap=False,
        multilang=False,
    )
    def mirror_explicit(self, subpath=None, **kwargs):
        path = request.httprequest.path
        query = request.httprequest.query_string.decode()
        if request.httprequest.method == "POST" and is_trial_path(path):
            return demo_ready_response()
        return self._mirror_response(path, query)

    @http.route("/mirror-asset", type="http", auth="public", sitemap=False)
    def mirror_asset(self, u=None, **kwargs):
        if not u or not u.startswith(("https://", "http://")):
            return request.not_found()
        allowed = ("https://www.odoo.com/", "https://odoocdn.com/", "https://download.odoocdn.com/")
        if not u.startswith(allowed):
            return request.not_found()
        # Asset URLs are content-hashed: cache them on disk forever.
        import hashlib
        from pathlib import Path

        cache = Path(__file__).resolve().parent.parent / "data" / "asset_cache"
        key = hashlib.sha256(u.encode()).hexdigest()
        body_file, type_file = cache / key, cache / (key + ".type")
        try:
            if body_file.is_file():
                body = body_file.read_bytes()
                ctype = type_file.read_text().strip() if type_file.is_file() else "application/octet-stream"
                if "css" in ctype:
                    body = _rewrite_css_urls(body)
                return request.make_response(body, headers=[("Content-Type", ctype)])
        except OSError:
            pass
        try:
            import urllib.request

            req = urllib.request.Request(u, headers={"User-Agent": "OdooComMirror/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
            try:
                cache.mkdir(parents=True, exist_ok=True)
                body_file.write_bytes(body)
                type_file.write_text(ctype)
            except OSError:
                pass
            if "css" in ctype:
                body = _rewrite_css_urls(body)
            return request.make_response(body, headers=[("Content-Type", ctype)])
        except Exception:
            # Offline (or upstream down): never leave a broken image on the
            # page - answer with a transparent 1x1 placeholder so the
            # mirror stays fully usable without internet. The real asset is
            # cached automatically on the next online visit.
            placeholder = (
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc````"
                b"\x00\x00\x00\x05\x00\x01\xa5\xf6E@\x00\x00\x00\x00IEND\xaeB`\x82"
            )
            return request.make_response(
                placeholder, headers=[("Content-Type", "image/png")]
            )

    @http.route(
        [
            "/appointment/micro-business-1-5-employees-7440",
            "/appointment/small-business-6-50-employees-181",
            "/appointment/midsized-company-51-250-employees-6865",
            "/appointment/micro-entreprise-1-5-employes-francais-10498",
            "/appointment/petite-entreprise-6-50-employes-francais-1481",
            "/appointment/empresas-pequenas-50-empleados-espanol-7511",
            "/appointment/large-company-250-employees-1113",
        ],
        type="http", auth="public", website=True, sitemap=False, multilang=False,
    )
    def appointment_exact(self, **kwargs):
        """Serve the exact odoo.com appointment page (captured clone)."""
        response = self._mirror_response(
            request.httprequest.path,
            request.httprequest.query_string.decode(),
        )
        response.headers["X-Appointment-Exact"] = "1"
        return response

    @http.route("/_static/<path:subpath>", type="http", auth="public", sitemap=False)
    def docs_static(self, subpath, **kwargs):
        """odoo.com documentation CSS/JS lives under /documentation/20.0/_static."""
        import hashlib
        import urllib.request
        from pathlib import Path

        url = "https://www.odoo.com/documentation/20.0/_static/" + subpath
        cache = Path(__file__).resolve().parent.parent / "data" / "asset_cache"
        key = hashlib.sha256(url.encode()).hexdigest()
        body_file, type_file = cache / key, cache / (key + ".type")
        try:
            if body_file.is_file():
                ctype = type_file.read_text().strip() if type_file.is_file() else "application/octet-stream"
                return request.make_response(body_file.read_bytes(), headers=[("Content-Type", ctype)])
        except OSError:
            pass
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OdooComMirror/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
            try:
                cache.mkdir(parents=True, exist_ok=True)
                body_file.write_bytes(body)
                type_file.write_text(ctype)
            except Exception:
                pass
            return request.make_response(body, headers=[("Content-Type", ctype)])
        except Exception:
            return request.not_found()

    def _mirror_response(self, path: str, query: str):
        if not mirror_path_allowed(path):
            return request.redirect(f"{_ODOO_ORIGIN}{path}", local=False)
        base = request.httprequest.url_root
        try:
            body, ctype = get_mirror_page(path, query, base)
        except UpstreamRedirect as exc:
            return request.redirect(exc.location, local=False)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return request.not_found()
            # Forum and some blog URLs are blocked for this server's IP.
            # Send the browser to odoo.com, where the visitor can open them.
            return request.redirect(f"{_ODOO_ORIGIN}{path}", local=False)
        except Exception:
            return request.redirect(f"{_ODOO_ORIGIN}{path}", local=False)
        if path.startswith("/appointment/") and "/info" in path:
            from datetime import datetime
            from urllib.parse import parse_qs

            picked = parse_qs(query).get("date_time", [""])[0]
            if picked:
                text = body.decode("utf-8", errors="replace")
                text = re.sub(
                    r'(name="datetime_str" value=")[^"]*(")',
                    lambda m: m.group(1) + picked + m.group(2),
                    text,
                )
                try:
                    when = datetime.strptime(picked, "%Y-%m-%d %H:%M:%S")
                    label = f"{when:%b} {when.day}, {when.year} - {when:%H:%M}"
                except ValueError:
                    label = ""
                if label:
                    text = re.sub(
                        r"[A-Z][a-z]{2} \d{1,2}, \d{4} - \d{2}:\d{2}",
                        label,
                        text,
                    )
                    text = re.sub(
                        r'(<span data-oe-type="datetime" data-oe-expression="datetime_object">)'
                        r'\d{2}:\d{2}(</span>)',
                        lambda m: m.group(1) + when.strftime("%H:%M") + m.group(2),
                        text,
                    )
                body = text.encode("utf-8")
        if "text/html" in ctype:
            # Cached odoo.com pages still need local live-chat wiring; don't
            # rely on _inject_livechat_shim having run at cache time.
            body = _inject_livechat_shim(
                body.decode("utf-8", errors="replace"), base
            ).encode("utf-8")
            if is_trial_path(path):
                from odoo.addons.odoo_com_my.controllers.ai_builder import (
                    inject_ai_builder_button,
                )

                body = localize_trial_page(body.decode("utf-8", errors="replace")).encode("utf-8")
                body = inject_ai_builder_button(body)
            elif path in ("", "/"):
                from odoo.addons.odoo_com_my.controllers.ai_builder import (
                    inject_home_ai_button,
                )

                body = inject_home_ai_button(body)
            user = request.env.user
            logged_in = bool(user) and not user._is_public()
            body = reflect_local_login(body, logged_in)
            if logged_in:
                body = show_local_user(body)
            body = inject_local_csrf(body, request.csrf_token())
            # odoo.com's Turnstile site key only works on odoo.com; on this
            # local clone it fails and blocks form submits. Disable it.
            body = re.sub(
                rb'"turnstile_site_key":\s*"[^"]*"',
                b'"turnstile_site_key": ""',
                body,
            )
        return request.make_response(
            body,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com"),
                ("Cache-Control", "no-store"),
            ],
        )

_TRIAL_DB_NAME_REGEX = re.compile(r"^[a-z0-9][a-z0-9-]{2,}[a-z0-9]$")
_TRIAL_RESERVED_DOMAINS = {
    "odoo", "www", "admin", "api", "app", "apps", "mail", "demo", "test",
    "saas", "accounts", "my", "upgrade", "download", "master",
    "postgres", "template0", "template1", "localhost",
}
_USED_DOMAINS_KEY = "odoo_com_my.used_domains"


def _trial_used_domains():
    raw = request.env["ir.config_parameter"].sudo().get_str(_USED_DOMAINS_KEY, "[]")
    try:
        return set(json.loads(raw))
    except ValueError:
        return set()


def _trial_available_db_name(wanted: str) -> str:
    """Same contract as odoo.com's trial-check-dbname: return the wanted
    domain when it is free, the first free suffixed variant when it is
    taken, or an empty string when the name can never be valid."""
    if not _TRIAL_DB_NAME_REGEX.match(wanted) or not 4 <= len(wanted) <= 50:
        return ""
    taken = _trial_used_domains() | _TRIAL_RESERVED_DOMAINS
    if wanted not in taken:
        return wanted
    suffix = 1
    while f"{wanted}-{suffix}" in taken:
        suffix += 1
    return f"{wanted}-{suffix}"


class OdooComTrial(http.Controller):
    """Local answers for the RPCs odoo.com's trial widget calls.

    The mirrored trial page runs odoo.com's own SubscriptionWidget bundle,
    which expects these endpoints on the same origin. The demo database
    stands in for the SaaS: domains already used by earlier local trials
    are unavailable, exactly like taken subdomains on odoo.com.
    """

    @http.route("/saas_worker/const.json", type="http", auth="public", sitemap=False)
    def saas_worker_consts(self):
        return request.make_json_response({
            "MASTER": "https://master.odoo.com",
            "SAAS_BASE_URL": "odoo.com",
            "SCHEME": "https",
            "WEBSITE": "https://www.odoo.com",
            "OAUTH_BASE_URL": "https://accounts.odoo.com",
            "ONE_APP_FREE_EXCLUDE": [
                "delivery_dhl", "delivery_ups", "delivery_usps", "delivery_fedex",
                "delivery_temando", "sale_ebay", "crm_voip", "voip",
                "delivery_bpost", "delivery_easypost", "sale_amazon",
            ],
            "EDU_PREFIX": "edu-",
        })

    @http.route("/odoo-enterprise/trial-check-dbname", type="jsonrpc", auth="public", sitemap=False)
    def trial_check_dbname(self, db_name="", **kw):
        return _trial_available_db_name((db_name or "").strip().lower())

    @http.route("/odoo-enterprise/trial-hint", type="jsonrpc", auth="public", sitemap=False)
    def trial_hint(self, **kw):
        return {"success": False}

    @http.route("/odoo-enterprise/submit-trial", type="jsonrpc", auth="public", sitemap=False)
    def submit_trial(self, **kw):
        wanted = (kw.get("db_name") or "").strip().lower()
        final = _trial_available_db_name(wanted) or _trial_available_db_name("my-website")
        used = _trial_used_domains()
        used.add(final)
        request.env["ir.config_parameter"].sudo().set_str(
            _USED_DOMAINS_KEY, json.dumps(sorted(used))
        )
        from urllib.parse import urlencode

        demo_url = _demo_url(final)
        params = {}
        selected = (kw.get("selected_app") or "").strip()
        apps = ["app_" + a.strip() for a in re.split(r"[:,]", selected) if a.strip()]
        if apps:
            params["apps"] = ",".join(apps)
        # Like odoo.com, the trial instance takes the identity from the
        # signup form: the user name, the company name and the email.
        for src_key, dst_key in (("username", "name"), ("company_name", "company"), ("email", "email")):
            value = (kw.get(src_key) or "").strip()
            if value:
                params[dst_key] = value
        # A signed-in visitor owns the trial (odoo.com ties trials to the
        # account, not to whatever the form's email field says).
        user = request.env.user
        if user and not user._is_public():
            owner = (user.email or user.login or "").strip().lower()
            if owner:
                params["email"] = owner
        params["domain"] = final
        return {"redirect": f"{demo_url}?{urlencode(params)}"}


# Plan -> default apps, mirroring what odoo.com includes in each plan.
_CHECKOUT_PLAN_APPS = {
    "standard": [
        "app_website", "app_crm", "app_sale_management", "app_account",
        "app_stock", "app_project", "app_purchase", "app_hr",
    ],
    "custom": [
        "app_website", "app_website_sale", "app_crm", "app_sale_management",
        "app_account", "app_stock", "app_project", "app_purchase", "app_mrp",
        "app_point_of_sale", "app_hr", "app_hr_attendance",
        "app_hr_recruitment", "app_hr_holidays", "app_hr_expense",
    ],
}

# Plan -> (title, price per user per month when billed yearly).
_CHECKOUT_PLANS = {
    "standard": ("Standard", "24.90"),
    "custom": ("Custom", "49.00"),
}

# App groups shown on the order summary, with their trial app keys.
_CHECKOUT_APP_GROUPS = [
    ("Website", ["app_website", "app_website_sale"]),
    ("Sales & CRM", ["app_crm", "app_sale_management"]),
    ("Finance", ["app_account", "app_hr_expense"]),
    ("Inventory & Purchase", ["app_stock", "app_purchase"]),
    ("Manufacturing", ["app_mrp", "app_maintenance"]),
    ("Point of Sale", ["app_point_of_sale", "app_pos_restaurant"]),
    ("Services", ["app_project", "app_timesheet_grid", "app_fleet"]),
    ("Human Resources", ["app_hr", "app_hr_attendance", "app_hr_recruitment", "app_hr_holidays"]),
    ("Marketing", ["app_mass_mailing", "app_mass_mailing_sms", "app_survey"]),
]

_APP_TITLES = {
    "app_website": "Website", "app_website_sale": "eCommerce",
    "app_crm": "CRM", "app_sale_management": "Sales",
    "app_account": "Invoicing", "app_hr_expense": "Expenses",
    "app_stock": "Inventory", "app_purchase": "Purchase",
    "app_mrp": "Manufacturing", "app_maintenance": "Maintenance",
    "app_point_of_sale": "Point of Sale", "app_pos_restaurant": "Restaurant",
    "app_project": "Project", "app_timesheet_grid": "Timesheets",
    "app_fleet": "Fleet", "app_hr": "Employees",
    "app_hr_attendance": "Attendances", "app_hr_recruitment": "Recruitment",
    "app_hr_holidays": "Time Off", "app_mass_mailing": "Email Marketing",
    "app_mass_mailing_sms": "SMS Marketing", "app_survey": "Survey",
}

_CHECKOUT_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"/><title>Checkout | Odoo</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;font-family:-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;background:#f6f7fa;color:#202325}}
nav{{background:#fff;border-bottom:1px solid #e9ecef;padding:14px 32px;display:flex;align-items:center;justify-content:space-between}}
nav .logo{{font-size:22px;font-weight:700;color:#714B67;text-decoration:none}}
nav .step{{color:#6c757d;font-size:14px}}
main{{max-width:1080px;margin:36px auto;padding:0 24px;display:grid;grid-template-columns:1.6fr 1fr;gap:24px}}
@media(max-width:900px){{main{{grid-template-columns:1fr}}}}
.card{{background:#fff;border:1px solid #e9ecef;border-radius:8px;padding:28px;box-shadow:0 1px 3px rgba(0,0,0,.04)}}
h1{{font-size:22px;font-weight:600;margin:0 0 20px}}
h2{{font-size:16px;font-weight:600;margin:0 0 14px}}
label{{display:block;font-size:13px;font-weight:600;color:#495057;margin:14px 0 6px}}
input[type=text],input[type=email],input[type=tel],input[type=number]{{width:100%;padding:10px 12px;border:1px solid #ced4da;border-radius:5px;font-size:14px}}
input[readonly]{{background:#f8f9fa;color:#6c757d}}
.hint{{font-size:12px;margin-top:6px;min-height:16px}}
.hint.ok{{color:#198754}}.hint.warn{{color:#b8860b}}.hint.err{{color:#dc3545}}
.demo-banner{{background:#fdf3e7;border:1px solid #f5d9a8;color:#8a5a00;padding:10px 14px;border-radius:6px;font-size:13px;margin-bottom:18px}}
.row{{display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid #f1f3f5;font-size:14px}}
.row:last-of-type{{border-bottom:none}}
.row .k{{color:#6c757d}}.row .v{{font-weight:600}}
.total{{font-size:17px;font-weight:700;color:#714B67}}
.plan-badge{{background:#e9d8e5;color:#714B67;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;padding:3px 8px;border-radius:10px}}
.apps{{margin:14px 0}}
.app-group{{margin-bottom:10px}}
.app-group>div:first-child{{font-size:12px;font-weight:700;text-transform:uppercase;color:#868e96;margin-bottom:4px}}
.app-opt{{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:400;color:#495057;margin:3px 14px 3px 0;text-transform:none}}
button{{width:100%;background:#714B67;color:#fff;border:none;padding:13px;border-radius:5px;font-size:15px;font-weight:600;cursor:pointer;margin-top:18px}}
button:hover{{background:#5d3b55}}
.small{{color:#868e96;font-size:12px;margin-top:10px;text-align:center}}
</style></head><body>
<nav><a class="logo" href="/">Odoo</a><span class="step">Checkout</span></nav>
<main>
  <div class="card">
    <h1>Billing Information</h1>
    <form id="checkout" method="post" action="/pricing/checkout">
      <input type="hidden" name="plan" value="{plan}"/>
      <input type="hidden" name="price_by" value="yearly"/>
      <label>Full name</label>
      <input type="text" name="name" value="{name}" readonly/>
      <label>Email</label>
      <input type="email" name="email" value="{email}" readonly/>
      <label>Phone</label>
      <input type="tel" name="phone" value="{phone}" readonly/>
      <label>Company name</label>
      <input type="text" id="company" name="company" value="{company}" required placeholder="Your company"/>
      <label>Website domain</label>
      <input type="text" id="domain" name="domain" value="{domain}" required/>
      <div class="hint" id="domain-hint"></div>
    </form>
  </div>
  <div class="card">
    <h2>Order Summary</h2>
    <div class="row"><span class="k">Plan</span><span class="v">{plan_title} <span class="plan-badge">{plan}</span></span></div>
    <div class="row"><span class="k">Hosting</span><span class="v">Odoo Online</span></div>
    <div class="row"><span class="k">Users</span><span class="v"><input form="checkout" type="number" id="users" name="num_users" value="{users}" min="1" style="width:70px;text-align:right"/></span></div>
    <div class="row"><span class="k">Price / user / month</span><span class="v">${price}</span></div>
    <div class="row"><span class="k">Billed yearly</span><span class="v total" id="total">${total}</span></div>
    <div class="apps">
      <h2>Apps included</h2>
      {apps}
    </div>
    <div class="demo-banner">Local demo mode &mdash; no payment is required. Confirming starts your Odoo database right away.</div>
    <button form="checkout" type="submit">Confirm &amp; Start My Odoo</button>
    <div class="small">15-day free trial &middot; cancel anytime</div>
  </div>
</main>
<script>
var slug = function(s){{return (s||"").toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"").slice(0,50);}};
var price = {price_raw};
var company = document.getElementById("company");
var domain = document.getElementById("domain");
var users = document.getElementById("users");
var total = document.getElementById("total");
var hint = document.getElementById("domain-hint");
var companyTyped = {company_typed};
var timer = null;
function updateTotal(){{var n = Math.max(1, parseInt(users.value)||1); users.value = n; total.textContent = "$" + (price*n).toFixed(2);}}
function checkDomain(){{
  var val = slug(domain.value);
  if (!val){{hint.className="hint";hint.textContent="";return;}}
  fetch("/odoo-enterprise/trial-check-dbname",{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify({{jsonrpc:"2.0",method:"call",params:{{db_name:val}},id:1}})}})
    .then(function(r){{return r.json();}})
    .then(function(resp){{
      var res = (resp && resp.result) || "";
      if (!res){{hint.className="hint err";hint.textContent="This domain cannot be used.";return;}}
      if (res !== val){{domain.value = res;hint.className="hint warn";hint.textContent="Previous domain was unavailable, this one is suggested.";}}
      else{{hint.className="hint ok";hint.textContent="Domain available.";}}
    }}).catch(function(){{}});
}}
company.addEventListener("input",function(){{
  companyTyped = true;
  if(!domain.dataset.touched){{domain.value = slug(company.value);}}
  clearTimeout(timer);timer=setTimeout(checkDomain,700);
}});
domain.addEventListener("input",function(){{domain.dataset.touched="1";clearTimeout(timer);timer=setTimeout(checkDomain,700);}});
users.addEventListener("input",updateTotal);
if(!companyTyped){{domain.value = slug(company.value || "{domain_fallback}");}}
updateTotal();checkDomain();
</script>
</body></html>"""


def _slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return value[:50] or "my-website"


class OdooComCheckout(http.Controller):
    """Local demo checkout for the mirrored pricing-configurator page.

    The Buy now button of /pricing-configurator posts here. Instead of
    odoo.com's account creation + payment, the visitor gets an odoo.com
    style order summary; confirming starts a local trial database with the
    picked plan's apps, exactly like a purchase would provision a database
    on odoo.com. No login and no payment, like every other demo flow."""

    @http.route("/pricing/checkout", type="http", auth="public", website=True,
                sitemap=False, multilang=False, csrf=False)
    def pricing_checkout(self, **kw):
        from urllib.parse import urlencode

        plan = (kw.get("plan") or "").strip().lower()
        if plan not in _CHECKOUT_PLANS:
            plan = "standard"
        apps_selected = sorted(k for k in kw.keys() if k.startswith("app_"))

        # Confirm step: company/domain are filled -> start the database.
        if kw.get("company"):
            domain = _slug(kw.get("domain") or kw.get("company"))
            final = _trial_available_db_name(domain)
            if not final:
                final = _trial_available_db_name("my-website")
            params = {"domain": final}
            if apps_selected:
                params["apps"] = ",".join(apps_selected)
            for src_key, dst_key in (("name", "name"), ("company", "company"), ("email", "email")):
                value = (kw.get(src_key) or "").strip()
                if value:
                    params[dst_key] = value
            demo_url = _demo_url(final)
            return request.redirect(f"{demo_url}?{urlencode(params)}", local=False)

        # Summary step: show the order summary with billing info prefilled.
        plan_title, price = _CHECKOUT_PLANS[plan]
        defaults = set(_CHECKOUT_PLAN_APPS[plan])
        try:
            users_n = max(1, int(kw.get("num_users") or 1))
        except (TypeError, ValueError):
            users_n = 1
        company = (kw.get("company_name") or "").strip()
        domain_fallback = _slug(company or (kw.get("name") or "my-website"))
        groups = []
        for group_title, keys in _CHECKOUT_APP_GROUPS:
            opts = []
            for key in keys:
                checked = "checked" if (key in defaults or key in apps_selected) else ""
                opts.append(
                    f'<label class="app-opt"><input form="checkout" type="checkbox" '
                    f'name="{key}" value="1" {checked}/> {_APP_TITLES.get(key, key)}</label>'
                )
            groups.append(f'<div class="app-group"><div>{group_title}</div>{"".join(opts)}</div>')
        total = f"{float(price) * users_n:.2f}"
        page = _CHECKOUT_PAGE.format(
            plan=plan,
            name=(kw.get("name") or "").strip(),
            email=(kw.get("email") or "").strip(),
            phone=(kw.get("phone") or "").strip(),
            company=company,
            company_typed="true" if company else "false",
            domain=domain_fallback,
            domain_fallback=domain_fallback,
            users=users_n,
            price=price,
            price_raw=price,
            total=total,
            plan_title=plan_title,
            apps="".join(groups),
        )
        return request.make_response(page, headers=[("Content-Type", "text/html; charset=utf-8")])

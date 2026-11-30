"""odoo.com-styled login/signup pages for the trial databases.

The trial worker fetches the branded pages from the local odoo.com mirror
(:8069, which serves odoo.com's own HTML), swaps the CSRF token for the
visitor's trial session, and returns the page. POSTs fall through to the
native handlers, so authentication itself is unchanged. Any failure falls
back to the stock pages, so trials never break.
"""
import re
import urllib.request

from odoo import http
from odoo.http import request

CSRF_RE = re.compile(rb'(name="csrf_token"[^>]*value=")[^"]*(")')


def _branded_page(path):
    """Fetch the odoo.com-styled page from the local mirror and rewrite
    the CSRF token so the trial session accepts the form POST."""
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:8069{path}",
            headers={"User-Agent": "local-demo-branding/1.0"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
        token = request.csrf_token().encode()
        body = CSRF_RE.sub(lambda m: m.group(1) + token + m.group(2), body, count=1)
        if b'id="ld-hide-chrome"' not in body and b"</head>" in body:
            body = body.replace(
                b"</head>",
                b'<style id="ld-hide-chrome">#top{display:none !important}'
                b'#footer{display:none !important}</style></head>',
                1,
            )
        return body
    except Exception:
        return None




def _emergency_login():
    """Never 500: minimal branded login form posting to the native handler."""
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>Login | Odoo</title>"
        "<style>body{font-family:-apple-system,'Segoe UI',Roboto,sans-serif;"
        "background:#f6f7fa;display:flex;align-items:center;justify-content:center;"
        "min-height:100vh;margin:0}.card{background:#fff;padding:40px 48px;"
        "border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.08);width:340px}"
        "input{width:100%;box-sizing:border-box;padding:10px;margin:6px 0;"
        "border:1px solid #ced4da;border-radius:4px;font-size:14px}"
        "button{width:100%;background:#714B67;color:#fff;border:none;padding:12px;"
        "border-radius:4px;font-size:15px;font-weight:600;cursor:pointer;margin-top:10px}"
        "h1{font-size:20px;margin:0 0 18px;color:#202325}</style></head><body>"
        "<div class='card'><h1>Odoo Login</h1>"
        "<form method='post' action='/web/login'>"
        f"<input type='hidden' name='csrf_token' value='{request.csrf_token()}'/>"
        "<input name='login' placeholder='Email' required/>"
        "<input name='password' type='password' placeholder='Password' required/>"
        "<button type='submit'>Log in</button></form>"
        "<p style='text-align:center;margin-top:14px;font-size:13px'>"
        "<a href='/web/signup' style='color:#714B67'>Don't have an account?</a></p>"
        "</div></body></html>"
    )
    return request.make_response(html, headers=[("Content-Type", "text/html; charset=utf-8")])


class LocalDemoBranding(http.Controller):
    @http.route("/web/login", type="http", auth="public", sitemap=False, csrf=False)
    def branded_login(self, *args, **kw):
        if request.httprequest.method == "POST":
            from odoo.addons.web.controllers.home import Home

            return Home().web_login(*args, **kw)
        body = _branded_page("/web/login")
        if body is None:
            from odoo.addons.web.controllers.home import Home

            try:
                request.update_context(website_id=1)
                return Home().web_login(*args, **kw)
            except Exception:
                return _emergency_login()
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route("/web/signup", type="http", auth="public", website=True, sitemap=False, csrf=False)
    def branded_signup(self, *args, **kw):
        if request.httprequest.method == "POST":
            try:
                from odoo.addons.auth_signup.controllers.main import AuthSignupHome

                request.params.setdefault("confirm_password", request.params.get("password"))
                return AuthSignupHome().web_auth_signup(*args, **kw)
            except ImportError:
                return request.not_found()
        body = _branded_page("/web/signup")
        if body is None:
            try:
                from odoo.addons.auth_signup.controllers.main import AuthSignupHome

                request.update_context(website_id=1)
                return AuthSignupHome().web_auth_signup(*args, **kw)
            except ImportError:
                return request.not_found()
            except Exception:
                return request.redirect("/web/login")
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
        )

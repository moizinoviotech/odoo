import re
from pathlib import Path

from odoo import http
from odoo.http import request
from odoo.http.session import logout as clear_session

from odoo.addons.odoo_com_my.mirror.fetcher import (
    _inject_livechat_shim,
    get_mirror_page,
    inject_local_csrf,
    prepare_login_page,
    reflect_local_login,
    rewrite_html,
)
from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.web.controllers.session import Session


_SIGNUP_TEMPLATE = Path(__file__).resolve().parent.parent / "data" / "signup_page.html"
_NAV_HIDE_CSS = "<style>header,nav,.o_main_nav,.navbar,.o_header{display:none!important}</style>"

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


_LOGIN_ERROR_ALERT = _signup_error_alert("Wrong login or password. Please try again.")


def _inject_login_error(body):
    """Show a failed sign-in on the styled page, the way odoo.com does."""
    text = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else body
    return re.sub(
        r'(<form\b[^>]*class="oe_login_form"[^>]*>)',
        r"\1" + _LOGIN_ERROR_ALERT,
        text,
        count=1,
    ).encode("utf-8")


def strip_navbar(body):
    """Drop odoo.com's site header from the login/signup auth pages."""
    is_bytes = isinstance(body, bytes)
    text = body.decode("utf-8", errors="replace") if is_bytes else body
    text = re.sub(r"<header\b[^>]*>.*?</header>", "", text, flags=re.S | re.I)
    text = re.sub(r"<nav\b[^>]*>.*?</nav>", "", text, flags=re.S | re.I)
    if "</head>" in text:
        text = text.replace("</head>", _NAV_HIDE_CSS + "</head>", 1)
    else:
        text = _NAV_HIDE_CSS + text
    return text.encode("utf-8") if is_bytes else text


# The saved odoo.com auth pages embed Cloudflare Turnstile / reCAPTCHA:
# their remote scripts cannot load on a local, offline mirror and the
# widgets block form submission. Strip every trace of them; the demo has
# no bots to keep out.
_CAPTCHA_REMOTE_SCRIPT_RE = re.compile(
    r'<script[^>]+src="https://challenges\.cloudflare\.com/[^"]*"[^>]*>\s*</script>',
    re.I,
)
_CAPTCHA_WIDGET_RE = re.compile(
    r'<div[^>]+class="[^"]*(?:cf-turnstile|g-recaptcha)[^"]*"[^>]*>\s*</div>',
    re.I,
)
_CAPTCHA_INPUT_RE = re.compile(r'<input[^>]+name="turnstile_captcha"[^>]*>', re.I)


def strip_captcha(body):
    is_bytes = isinstance(body, bytes)
    text = body.decode("utf-8", errors="replace") if is_bytes else body
    text = _CAPTCHA_REMOTE_SCRIPT_RE.sub("", text)
    text = _CAPTCHA_WIDGET_RE.sub("", text)
    text = _CAPTCHA_INPUT_RE.sub("", text)
    text = re.sub(r' data-captcha="(signup|login)"', "", text)
    return text.encode("utf-8") if is_bytes else text


# odoo.com's signup page has a single password box; its scripts copy the
# value into the confirm_password field auth_signup validates. Mirror that
# locally: a hidden field plus a submit-time copy.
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


class OdooComSession(Session):
    """Log out even when the page still has odoo.com's saved CSRF token."""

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


class OdooComLoginMirror(AuthSignupHome):
    """odoo.com login AND signup layouts, also after failed attempts.

    Overrides web_login and web_auth_signup: the auth pages are odoo.com's
    own, posted back to this server; failures (wrong password, already
    registered email, mismatched passwords, ...) re-render those same pages
    with an error banner instead of Odoo's plain backend templates.
    """

    @http.route(website=True, auth="public", sitemap=False, multilang=False)
    def web_login(self, redirect=None, **kw):
        if kw.get("native"):
            return super().web_login(redirect=redirect, **kw)
        if request.env.user and not request.env.user._is_public():
            return request.redirect(redirect or kw.get("redirect") or "/my")
        if request.httprequest.method == "GET":
            styled = self._styled_login(redirect or "")
            return styled if styled is not None else super().web_login(redirect=redirect, **kw)
        response = super().web_login(redirect=redirect, **kw)
        if getattr(response, "template", None) == "web.login":
            styled = self._styled_login(redirect or "", error=True)
            if styled is not None:
                return styled
        return response

    def _styled_login(self, redirect="", error=False):
        query = request.httprequest.query_string.decode()
        try:
            body, ctype = get_mirror_page("/web/login", query, request.httprequest.url_root)
            body = inject_local_csrf(body, request.csrf_token())
            body = reflect_local_login(body, False)
            body = prepare_login_page(body, redirect)
            body = strip_captcha(body)
            body = strip_navbar(body)
            if error:
                body = _inject_login_error(body)
            body = _inject_livechat_shim(
                body.decode("utf-8", errors="replace"),
                request.httprequest.url_root,
            ).encode("utf-8")
        except Exception:
            return None
        return request.make_response(
            body,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com-login"),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route(website=True, auth="public", sitemap=False, multilang=False)
    def web_auth_signup(self, redirect=None, **kwargs):
        if kwargs.get("native"):
            return super().web_auth_signup(redirect=redirect, **kwargs)
        if request.httprequest.method == "GET":
            styled = self._styled_signup()
            return styled if styled is not None else super().web_auth_signup(redirect=redirect, **kwargs)
        response = super().web_auth_signup(redirect=redirect, **kwargs)
        if getattr(response, "template", None) == "auth_signup.signup":
            error = ((getattr(response, "qcontext", None) or {}).get("error")) or ""
            styled = self._styled_signup(error=error)
            if styled is not None:
                return styled
        return response

    def _styled_signup(self, error=""):
        try:
            body = _SIGNUP_TEMPLATE.read_bytes()
            body = rewrite_html(body, request.httprequest.url_root)
            body = inject_local_csrf(body, request.csrf_token())
            body = strip_captcha(body)
            body = strip_navbar(body)
            text = body.decode("utf-8", errors="replace")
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
            text = _inject_livechat_shim(
                text, request.httprequest.url_root
            )
            body = text.encode("utf-8")
        except Exception:
            return None
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("X-Odoo-Mirror", "odoo.com-signup"),
                ("Cache-Control", "no-store"),
            ],
        )

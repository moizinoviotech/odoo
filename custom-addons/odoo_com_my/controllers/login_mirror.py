import re
from pathlib import Path

from odoo import http
from odoo.http import request
from odoo.http.session import logout as clear_session

from odoo.addons.odoo_com_my.mirror.fetcher import (
    get_mirror_page,
    inject_local_csrf,
    prepare_login_page,
    reflect_local_login,
    rewrite_html,
)
from odoo.addons.web.controllers.home import Home
from odoo.addons.web.controllers.session import Session


_SIGNUP_TEMPLATE = Path(__file__).resolve().parent.parent / "data" / "signup_page.html"
_NAV_HIDE_CSS = "<style>header,nav,.o_main_nav,.navbar,.o_header{display:none!important}</style>"

_LOGIN_ERROR_ALERT = (
    '<div class="alert alert-danger clearfix text-center" role="alert" '
    'style="margin: 0 auto 16px; max-width: 400px;">'
    "Wrong login or password. Please try again.</div>"
)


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


class OdooComLoginMirror(Home):
    """odoo.com login layout, also after a failed sign-in attempt.

    Overrides web_login (GET and POST): the sign-in page is odoo.com's own,
    posted back to this server; a wrong password re-renders that same page
    with an error banner instead of Odoo's plain backend template.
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
            body = strip_navbar(body)
            if error:
                body = _inject_login_error(body)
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

    @http.route("/web/signup", type="http", auth="public", methods=["GET"], website=True, sitemap=False, multilang=False)
    def signup_get_mirror(self, **kwargs):
        """odoo.com signup layout (saved page), POST handled by auth_signup."""
        from odoo.addons.auth_signup.controllers.main import AuthSignupHome

        if kwargs.get("native"):
            return AuthSignupHome().web_auth_signup(**kwargs)
        try:
            body = _SIGNUP_TEMPLATE.read_bytes()
            body = rewrite_html(body, request.httprequest.url_root)
            body = inject_local_csrf(body, request.csrf_token())
            body = strip_navbar(body)
        except Exception:
            return AuthSignupHome().web_auth_signup(**kwargs)
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("X-Odoo-Mirror", "odoo.com-signup"),
                ("Cache-Control", "no-store"),
            ],
        )

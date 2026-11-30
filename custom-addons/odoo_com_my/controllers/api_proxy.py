from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request

from odoo.addons.html_editor.controllers.main import HTML_Editor
from odoo.addons.odoo_com_my.controllers.mirror import demo_ready_response
from odoo.addons.odoo_com_my.mirror.fetcher import proxy_http


class OdooComApiProxy(http.Controller):
    """Forward odoo.com-only frontend APIs so mirrored pages behave the same."""

    @http.route(
        [
            "/website/translations",
            "/website/translations/<path:subpath>",
            "/saas_worker/const.json",
            "/saas_worker/<path:subpath>",
        ],
        type="http",
        auth="public",
        csrf=False,
        sitemap=False,
    )
    def proxy_saas_api(self, subpath=None, **kwargs):
        return self._proxy_get()

    @http.route(
        [
            "/im_livechat/<path:subpath>",
            "/social_push_notifications/<path:subpath>",
            "/mail/action",
            "/help/agent_available",
            "/odoo-enterprise",
            "/odoo-enterprise/<path:subpath>",
            "/openerp_enterprise",
            "/openerp_enterprise/<path:subpath>",
            "/openerp_website/<path:subpath>",
            "/chatbot/<path:subpath>",
            "/html_editor/video_url/<path:subpath>",
            "/html_editor/static/<path:subpath>",
            "/website_sale/<path:subpath>",
            "/website_sale_stock/<path:subpath>",
            "/sign/<path:subpath>",
            "/unsplash/<path:subpath>",
        ],
        type="http",
        auth="public",
        csrf=False,
        methods=["GET", "POST"],
        sitemap=False,
    )
    def proxy_page_apis(self, subpath=None, **kwargs):
        """Calls the mirrored odoo.com JS makes against this host."""
        if request.httprequest.method == "POST":
            path = request.httprequest.path
            if path.startswith(("/odoo-enterprise", "/openerp_enterprise")):
                # Trial signups open the local demo, not a real odoo.com trial.
                return demo_ready_response()
            return self._proxy_post()
        return self._proxy_get()

    def _proxy_get(self):
        path = request.httprequest.path
        query = request.httprequest.query_string.decode()
        try:
            body, ctype, status = proxy_http("GET", path, query)
        except Exception:
            return request.not_found()
        return request.make_response(
            body,
            status=status,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com-api"),
            ],
        )

    def _proxy_post(self):
        path = request.httprequest.path
        query = request.httprequest.query_string.decode()
        payload = request.httprequest.get_data() or None
        content_type = request.httprequest.content_type
        try:
            body, ctype, status = proxy_http("POST", path, query, payload, content_type)
        except Exception:
            return request.not_found()
        return request.make_response(
            body,
            status=status,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com-api"),
            ],
        )


class OdooComShapes(HTML_Editor):
    """Local shape files are a small subset of odoo.com. Fall back to upstream."""

    @http.route()
    def shape(self, module, filename, **kwargs):
        try:
            return super().shape(module, filename, **kwargs)
        except NotFound:
            return OdooComApiProxy()._proxy_get()

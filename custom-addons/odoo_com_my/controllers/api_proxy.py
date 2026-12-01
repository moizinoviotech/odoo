import json
from pathlib import Path

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request

from odoo.addons.html_editor.controllers.main import HTML_Editor
from odoo.addons.odoo_com_my.controllers.mirror import demo_ready_response
from odoo.addons.odoo_com_my.mirror.fetcher import proxy_http


class OdooComApiProxy(http.Controller):
    """Forward odoo.com-only frontend APIs so mirrored pages behave the same."""

    @http.route(
        "/appointment/<int:appointment_type_id>/submit",
        type="http", auth="public", csrf=False, sitemap=False,
        methods=["GET", "POST"],
    )
    def appointment_submit_local(self, appointment_type_id, **kwargs):
        """Confirm locally instead of redirecting to odoo.com after booking."""
        name = kwargs.get("name", "")
        email = kwargs.get("email", "")
        when = kwargs.get("datetime_str", "")
        html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Meeting confirmed | Odoo</title>
<link rel="stylesheet" href="/mirror-asset?u=https%3A%2F%2Fodoocdn.com%2Fweb%2Fassets%2F1%2F00d8416%2Fweb.assets_frontend.min.css"/>
</head><body><div class="container py-5">
<h1>Your meeting is confirmed!</h1>
<p>Thank you{(' ' + str(name)) if name else ''}, your appointment has been booked.</p>
<ul><li>When: {when}</li><li>Email: {email}</li><li>Duration: 1 hour</li><li>Online</li></ul>
<p><a class="btn btn-primary" href="/">Back to homepage</a></p>
</div></body></html>"""
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route(
        "/appointment/<int:appointment_type_id>/get_availability_data",
        type="jsonrpc", auth="public", csrf=False, sitemap=False,
    )
    def appointment_availability(self, appointment_type_id, **kwargs):
        """Return odoo.com's captured slot data so the calendar renders fully."""
        path = Path(__file__).resolve().parent.parent / "data" / "availability" / (
            f"avail_{appointment_type_id}.json"
        )
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, str):
                payload = json.loads(payload)
            return payload.get("result", payload)
        except (OSError, ValueError):
            return {"slots": []}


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
            "/appointment",
            "/appointment/<path:subpath>",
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
        # Nothing on this local clone should talk to odoo.com for writes: those
        # calls (AI, credits, trial RPCs, live chat, etc.) answer with errors
        # such as "You do not have enough credits to submit this request".
        # Answer locally in the shape odoo.com's JSON-RPC endpoints expect.
        payload = request.httprequest.get_data() or b""
        body = '{"jsonrpc": "2.0", "id": null, "result": {}}'
        try:
            import json
            data = json.loads(payload or b"{}")
            if isinstance(data, dict):
                body = json.dumps({
                    "jsonrpc": "2.0",
                    "id": data.get("id"),
                    "result": {},
                })
        except Exception:
            pass
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "application/json"),
                ("X-Odoo-Mirror", "local-api"),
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

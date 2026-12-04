"""Compatibility stubs for odoo.com's newer mirrored frontend assets.

The mirrored pages ship odoo.com's current ``web.assets_frontend_lazy``
bundle, which is newer than the vendored Odoo build and asks for
``/mail/data`` when it boots the public mail store. This local Odoo only
exposes ``/mail/store``; without a stub the browser logs a 404 /
``ConnectionLostError`` on every mirrored page. Public visitors have no
mail session here, so an empty store is the correct, harmless answer.
"""

from odoo import http


class MirrorCompat(http.Controller):
    @http.route("/mail/data", type="json", auth="public", csrf=False,
                sitemap=False)
    def mail_data(self, **kw):
        return {}

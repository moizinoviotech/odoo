from odoo import api, models
from odoo.http import request


class Website(models.Model):
    _inherit = "website"

    @api.model
    def configurator_apply(self, **kwargs):
        res = super().configurator_apply(**kwargs)
        # eCommerce trials land on the shop page in the builder instead of
        # the homepage, so the picked app is visible right away. The flag is
        # consumed by the /website/lang/default redirect that the
        # configurator performs right after this call.
        sale = self.env["ir.module.module"].sudo().search_count(
            [("name", "=", "website_sale"), ("state", "=", "installed")], limit=1
        )
        if sale and getattr(request, "session", None) is not None:
            request.session["local_demo_landing"] = "/shop"
        return res

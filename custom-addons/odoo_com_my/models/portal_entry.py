from odoo import models

# Match odoo.com /my: these cards stay visible even with no documents yet.
_ALWAYS_VISIBLE = {
    "Your Invoices",
    "Your Orders",
    "Affiliation Program",
    "Addresses",
    "Connection & Security",
}


class PortalEntry(models.Model):
    _inherit = "portal.entry"

    def _filter_visible_portal_cards(self):
        visible = super()._filter_visible_portal_cards()
        pinned = self.filtered(lambda entry: entry.name in _ALWAYS_VISIBLE)
        return (visible | pinned).sorted(key=lambda e: (e.sequence, e.id))
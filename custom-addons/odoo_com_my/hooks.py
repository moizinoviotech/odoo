import re
from pathlib import Path

from odoo.modules.module import get_module_path

from odoo.addons.odoo_com_my.mirror.fetcher import warm_cache

_ODOO_COM = "https://www.odoo.com"
_MIRROR_HOME = "/odoo_com_home"


def _localize_odoo_links(html: str) -> str:
    if not html:
        return html
    html = html.replace(f"{_ODOO_COM}", "")
    return re.sub(r'href="/([^"#][^"]*)"', r'href="/\1"', html)


def _load_mega_menu(name: str) -> str:
    path = Path(get_module_path("odoo_com_my")) / "data" / name
    return _localize_odoo_links(path.read_text())


def post_init_hook(env):
    website = env["website"].search([], limit=1)
    if website:
        website.name = "Odoo"
        website.homepage_url = _MIRROR_HOME
    for xmlid, active in (
        ("website.option_header_brand_logo", False),
        ("website.option_header_brand_name", True),
        ("website.template_footer_slideout", True),
    ):
        view = env.ref(xmlid, raise_if_not_found=False)
        if view:
            view.active = active

    env["portal.entry"].search([
        (
            "name",
            "in",
            [
                "Payment Methods",
                "Discuss",
                "Subscribed Newsletters",
                "Quotations to review",
                "Our Invoices",
                "Invoices to pay",
            ],
        ),
    ]).write({"show_in_portal": False})

    user = env["res.users"].search([("login", "=", "moiz@inoviotech.com")], limit=1)
    if user:
        country = env.ref("base.pk", raise_if_not_found=False)
        user.partner_id.write(
            {
                "name": "moiz",
                "email": "moiz@inoviotech.com",
                "street": "Pakistan",
                "country_id": country.id if country else False,
            }
        )

    if not website:
        return
    root = env["website.menu"].search([
        ("website_id", "=", website.id),
        ("parent_id", "=", False),
    ], limit=1)
    if not root:
        return
    root.child_id.unlink()
    menus = [
        ("Apps", "#", _load_mega_menu("mega_apps.html"), 10),
        ("Industries", "#", _load_mega_menu("mega_industries.html"), 20),
        ("Community", "#", _load_mega_menu("mega_community.html"), 30),
        ("Pricing", "/pricing", False, 40),
        ("Help", "/help", False, 50),
    ]
    Menu = env["website.menu"]
    for name, url, mega, sequence in menus:
        values = {
            "name": name,
            "website_id": website.id,
            "parent_id": root.id,
            "sequence": sequence,
            "is_mega_menu": bool(mega),
        }
        if mega:
            values["mega_menu_content"] = mega
        else:
            values["url"] = url
        Menu.create(values)

    warm_cache(
        [
            "/",
            "/my",
            "/pricing",
            "/help",
            "/trial",
            "/web/login",
            "/app/accounting",
            "/app/sales",
            "/app/crm",
        ],
        base_url="http://127.0.0.1:8069",
    )

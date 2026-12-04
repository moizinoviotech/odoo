{
    "name": "Odoo.com account page",
    "version": "20.0.1.0.0",
    "category": "Website",
    "summary": "Match the local /my page to the public odoo.com account layout",
    "depends": ["website", "portal", "sale", "im_livechat", "website_livechat"],
    "data": [
        "views/header_cleanup.xml",
        "views/footer.xml",
        "views/header.xml",
        "views/login.xml",
        "views/portal.xml",
        "views/portal_pages.xml",
        "views/portal_mirror_help.xml",
        "views/affiliation.xml",
        "data/portal_entry.xml",
        "data/livechat.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "odoo_com_my/static/src/scss/footer.scss",
            "odoo_com_my/static/src/scss/portal.scss",
            "odoo_com_my/static/src/js/navbar_fix.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "license": "LGPL-3",
}

import json
import logging
import os
import re
import urllib.error
import uuid

import odoo
from odoo import SUPERUSER_ID, api, http
from odoo.tools import config
from odoo.http import request
from odoo.http.session import authenticate, save_session

_logger = logging.getLogger(__name__)

from odoo.addons.portal.controllers.portal import CustomerPortal

from odoo.addons.odoo_com_my.mirror.fetcher import (
    _ODOO_ORIGIN,
    UpstreamRedirect,
    _inject_livechat_shim,
    get_mirror_page,
    inject_local_csrf,
    personalize_account_home,
    proxy_jsonrpc,
    read_odoo_com_cookie_header,
    rewrite_html,
    show_local_user,
)


class OdooComPortalMirror(CustomerPortal):
    """Serve the real odoo.com customer portal HTML (session cookies on disk)."""

    def _exact_response(self, path: str):
        """Return the exact odoo.com page captured from the logged-in browser."""
        try:
            body, ctype = get_mirror_page(
                path,
                request.httprequest.query_string.decode(),
                request.httprequest.url_root,
            )
        except Exception:
            return None
        if "text/html" in ctype:
            user = request.env.user
            if user and not user._is_public():
                body = show_local_user(body)
            body = inject_local_csrf(body, request.csrf_token())
            body = _inject_livechat_shim(
                body.decode("utf-8", errors="replace"),
                request.httprequest.url_root,
            ).encode("utf-8")
        return request.make_response(
            body,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com-exact"),
                ("Cache-Control", "no-store"),
            ],
        )

    def _mirror_portal(self, path: str) -> http.Response:
        query = request.httprequest.query_string.decode()
        base = request.httprequest.url_root
        try:
            body, ctype = get_mirror_page(path, query, base, force_refresh=False)
        except UpstreamRedirect as exc:
            return request.redirect(exc.location, local=False)
        except urllib.error.HTTPError:
            # An expired/invalid odoo.com session means the mirror cannot be
            # used; callers fall back to the local portal.
            raise
        except Exception:
            # No odoo.com session/cached page -> let the caller fall back to
            # the real, working local Odoo portal instead of a dead-end
            # "refresh your odoo.com session" help page.
            raise
        if "text/html" in ctype:
            user = request.env.user
            if user and not user._is_public():
                body = show_local_user(body)
            body = inject_local_csrf(body, request.csrf_token())
            body = _inject_livechat_shim(
                body.decode("utf-8", errors="replace"), base
            ).encode("utf-8")
        return request.make_response(
            body,
            headers=[
                ("Content-Type", ctype),
                ("X-Odoo-Mirror", "odoo.com-portal"),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route(["/my", "/my/home"], type="http", auth="user", website=True, multilang=False)
    def home(self, **kw):
        exact = self._exact_response("/my")
        if exact is not None:
            return exact
        user = request.env.user
        partner = user.partner_id
        identity = dict(
            name=partner.name or user.name,
            email=partner.email or user.login,
            street=partner.street or "",
            phone=partner.phone or "",
            avatar_url=f"/web/image/res.users/{user.id}/avatar_128",
        )
        try:
            response = self._mirror_portal("/my")
            data = response.get_data() or b""
            if b"My account" in data and b"Refresh your odoo.com session" not in data:
                response.set_data(personalize_account_home(data, **identity))
                return response
        except Exception:
            pass
        # The live mirror needs an odoo.com session this PC does not have.
        # Build the page from the captured odoo.com shell (exact header,
        # navbar, footer and CDN assets) with the local account content.
        try:
            native = super().home(**kw)
            native.flatten()
            shell = _odoo_portal_shell()
            merged = _graft_portal_page(
                shell,
                native.get_data(as_text=True),
                "My account",
                body_class=" o_portal o_portal_my_home o_footer_effect_enable",
                wrap_class=" o_portal o_portal_my_home",
            )
            if merged:
                # The local portal content already carries this user's real
                # name and email; do not overwrite the account card titles.
                return self._account_response(merged)
        except Exception:
            _logger.exception("Could not build the odoo.com-style /my page")
        return super().home(**kw)

    @http.route(
        "/my/security",
        type="http",
        auth="user",
        website=True,
        methods=["GET", "POST"],
        multilang=False,
        sitemap=False,
    )
    def security(self, **post):
        """Connection & Security, in the odoo.com header and footer."""
        exact = self._exact_response("/my/security")
        if exact is not None:
            return exact
        return self._show_portal_page(
            super().security(**post),
            "Security",
            body_class=" o_portal_portal_my_security",
            wrap_class="  o_portal  o_portal_my_security  o_footer_effect_enable",
        )

    @http.route(
        "/my/addresses",
        type="http",
        auth="user",
        website=True,
        readonly=True,
        multilang=False,
        sitemap=False,
    )
    def my_addresses(self, **query_params):
        """Delivery and billing addresses, in the same portal frame as odoo.com."""
        exact = self._exact_response("/my/addresses")
        if exact is not None:
            return exact
        return self._show_portal_page(
            super().my_addresses(**query_params),
            "My addresses",
            body_class=" o_portal_my_addresses",
            wrap_class="  o_portal  o_portal.my_addresses  o_footer_effect_enable",
            breadcrumb='<li class="breadcrumb-item">Addresses</li>',
        )

    @http.route(
        "/my/address",
        type="http",
        methods=["GET"],
        auth="user",
        website=True,
        sitemap=False,
        readonly=True,
        multilang=False,
    )
    def portal_address(self, partner_id=None, address_type="billing", use_delivery_as_billing=False, **query_params):
        """Add or edit an address on the portal page."""
        response = super().portal_address(
            partner_id=partner_id,
            address_type=address_type,
            use_delivery_as_billing=use_delivery_as_billing,
            **query_params,
        )
        return self._show_portal_page(
            response,
            "Address Management",
            body_class=" o_portal_address_management",
            wrap_class="  o_portal  o_address_management  o_footer_effect_enable",
            breadcrumb='<li class="breadcrumb-item">Details</li>',
        )

    @http.route(
        "/my/account",
        type="http",
        auth="user",
        website=True,
        multilang=False,
        sitemap=False,
    )
    def account(self, **kwargs):
        """Edit the main address. The saved odoo.com copy of this page is a login screen."""
        exact = self._exact_response("/my/account")
        if exact is not None:
            return exact
        return self._show_portal_page(
            super().account(**kwargs),
            "Contact Details",
            body_class=" o_portal_portal_my_details",
            wrap_class="  o_portal  o_contact_details  o_footer_effect_enable",
            breadcrumb='<li class="breadcrumb-item">Details</li>',
        )

    @http.route(
        ["/my/affiliations", "/my/affiliation"],
        type="http",
        auth="user",
        website=True,
        multilang=False,
        sitemap=False,
    )
    def affiliations(self, **kw):
        """odoo.com affiliation page: create a tracked link and copy it."""
        exact = self._exact_response("/my/affiliations")
        if exact is not None:
            return exact
        response = request.render(
            "odoo_com_my.affiliation_body",
            {"links": _affiliation_links()},
        )
        return self._show_portal_page(
            response,
            "My Affiliations",
            body_class=" o_website_affiliation_portal_my_affiliation",
            wrap_class="  o_portal  o_my_affiliations  o_footer_effect_enable",
            breadcrumb='<li name="affiliation_breadcrumb" class="breadcrumb-item active ">Affiliation</li>',
        )

    @http.route("/my/affiliation/new", type="jsonrpc", auth="user", website=True, methods=["POST"])
    def affiliation_new(self, url=None, prefix=None, **kw):
        """Same call the odoo.com affiliation page makes when you create a link."""
        from odoo.exceptions import UserError, ValidationError

        url = (url or "").strip()
        prefix = (prefix or "").strip()
        if url.startswith("/"):
            url = f"{_ODOO_ORIGIN}{url}"
        if not url:
            return {"success": False, "message": "URL is required"}
        if prefix and (len(prefix) < 4 or not re.fullmatch(r"[A-Za-z0-9_-]+", prefix)):
            return {
                "success": False,
                "message": "Preferred code must be at least 4 characters long.",
            }
        if prefix and not prefix.startswith("aff-"):
            prefix = f"aff-{prefix}"
        if prefix and request.env["link.tracker.code"].sudo().search_count([("code", "=", prefix)]):
            return {"success": False, "message": "This code is already used."}
        label = f"odoo-com-affiliate:{request.env.user.id}:{prefix or uuid.uuid4().hex}"
        try:
            with request.env.cr.savepoint():
                tracker = request.env["link.tracker"].sudo().create({
                    "url": url,
                    "title": url,
                    "label": label,
                })
                if prefix:
                    tracker.code = prefix
        except (UserError, ValidationError, ValueError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "code": tracker.code}

    def _show_portal_page(self, response, title, body_class="", wrap_class="", breadcrumb=""):
        """Keep this portal page's own content, and use the odoo.com header and footer."""
        try:
            shell = _portal_shell()
            response.flatten()
            local = response.get_data(as_text=True)
            merged = _graft_portal_page(
                shell,
                local,
                title,
                body_class=body_class,
                wrap_class=wrap_class,
                breadcrumb=breadcrumb,
            )
        except Exception:
            _logger.exception("Could not show %s", title)
            return response
        if not merged:
            return response
        return self._account_response(merged)

    @http.route(
        '/my/address/country_info/<model("res.country"):country>',
        type="jsonrpc",
        auth="public",
        methods=["POST"],
        website=True,
        readonly=True,
    )
    def portal_address_country_info(self, country, address_type, **kwargs):
        """Also return the field names the odoo.com address script reads."""
        result = super().portal_address_country_info(country, address_type, **kwargs)
        states = (result.get("selection") or {}).get("state_id") or []
        result["states"] = [[state["id"], state["name"], state.get("code") or ""] for state in states]
        result["state_required"] = bool(country.state_required)
        fields = list(result.get("address_fields") or [])
        if "street" not in fields:
            fields.append("street")
        if "zip" in (result.get("address_fields") or []) and "zip" not in fields:
            fields.append("zip")
        if "city_id" not in fields and "city" not in fields:
            fields.append("city")
        result["fields"] = fields
        result["phone_code"] = country.phone_code or 0
        return result

    def _in_account_shell(self, response, title, class_name, tag="div", back=""):
        try:
            shell = _portal_shell()
            response.flatten()
            local = response.get_data(as_text=True)
            if tag == "div":
                _at, inner = _div_with_class(local, class_name)
            else:
                _at, inner = _element_with_class(local, tag, class_name)
            if not inner:
                return response
            if back:
                inner = _page_head(back, title) + inner
            merged = _embed_in_column(shell, inner, title)
        except Exception:
            _logger.exception("Could not place %s in the account page", title)
            return response
        if not merged:
            return response
        return self._account_response(merged)

    def _in_portal_page(self, response, title, class_name):
        """Header and footer from odoo.com, with this page in the portal column."""
        try:
            shell, _ctype = get_mirror_page("/my", "", request.httprequest.url_root)
            response.flatten()
            local = response.get_data(as_text=True)
            _at, inner = _div_with_class(local, class_name)
            if not inner:
                inner = local
            merged = _embed_in_portal_wrap(shell, inner, title)
        except Exception:
            _logger.exception("Could not place %s in the portal page", title)
            return response
        if not merged:
            return response
        return self._account_response(merged)

    def _account_response(self, html: str):
        user = request.env.user
        if user and not user._is_public():
            html = show_local_user(html.encode("utf-8")).decode("utf-8")
        body = inject_local_csrf(html.encode("utf-8"), request.csrf_token())
        body = _inject_livechat_shim(
            body.decode("utf-8", errors="replace"),
            request.httprequest.url_root,
        ).encode("utf-8")
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("X-Odoo-Mirror", "odoo.com-portal"),
                ("Cache-Control", "no-store"),
                ("X-Frame-Options", "SAMEORIGIN"),
            ],
        )

    def _invoices_response(self):
        """odoo.com invoice page with this user's real local invoices."""
        try:
            body, _ctype = get_mirror_page(
                "/my/invoices", "", request.httprequest.url_root
            )
            html = body.decode("utf-8", errors="replace")
        except Exception:
            return None
        user = request.env.user
        try:
            partner = user.partner_id
            moves = request.env["account.move"].sudo().search(
                [("move_type", "=", "out_invoice"), ("partner_id", "=", partner.id)],
                limit=50,
            )
            if moves:
                rows = "".join(
                    "<tr><td class='ps-0'>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                        m.name, m.invoice_date or "", 
                        f"{m.currency_id.symbol}{m.amount_total:.2f}",
                        "Paid" if m.payment_state == "paid" else "Open",
                    )
                    for m in moves
                )
                table = (
                    '<div class="o_portal_my_home"><table class="table table-sm">'
                    '<thead><tr><th>Invoice</th><th>Date</th><th>Amount</th>'
                    '<th>Status</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
                )
                html = html.replace(
                    '<p class="alert alert-warning">'
                    'There are currently no invoices and payments for your account.</p>',
                    table, 1,
                )
        except Exception:
            pass
        if user and not user._is_public():
            html = show_local_user(html.encode("utf-8")).decode("utf-8")
        html = inject_local_csrf(html.encode("utf-8"), request.csrf_token()).decode("utf-8")
        return request.make_response(
            html.encode("utf-8"),
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("X-Odoo-Mirror", "odoo.com-invoices"),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route(
        [
            "/my/invoices",
            "/my/invoices/<path:subpath>",
            "/my/orders",
            "/my/orders/<path:subpath>",
            "/my/partner",
            "/my/quotes",
            "/my/payment_method",
        ],
        type="http",
        auth="user",
        website=True,
        multilang=False,
    )
    def mirror_my_pages(self, **kw):
        path = request.httprequest.path
        if path.startswith("/my/invoices"):
            invoices = self._invoices_response()
            if invoices is not None:
                return invoices
        try:
            return self._mirror_portal(path)
        except Exception:
            # Mirror unavailable (no odoo.com session) -> serve the real
            # local portal page for this URL instead of a help screen.
            _logger.warning("Could not mirror %s; using local portal", path)
            native = (
                ("/my/invoices", "my_invoices"),
                ("/my/orders", "my_orders"),
                ("/my/quotes", "my_quotes"),
                ("/my/payment_method", "my_payment_method"),
                ("/my/partner", "my_partner"),
            )
            for prefix, method in native:
                if path.startswith(prefix) and hasattr(super(), method):
                    return getattr(super(), method)(**kw)
            # Last resort: a real local page, never a "refresh session" notice.
            return super().home(**kw)

    @http.route(
        "/my/databases/connect/<string:dbname>",
        type="http", auth="public", csrf=False, sitemap=False,
    )
    def database_connect(self, dbname, **kw):
        """odoo.com-style Connect: one click lands you inside the chosen
        database. Each database lives on its own server, so the browser is
        sent to that server, which signs the visitor in automatically."""
        trials = {}
        try:
            with open(
                config["data_dir"] + "/trial_registry.json", encoding="utf-8-sig"
            ) as f:
                trials = json.load(f)
        except (OSError, ValueError):
            pass
        if os.path.isfile(
            os.path.join(
                config["data_dir"], "standalone", dbname, "index.html"
            )
        ):
            # From-scratch static site: no Odoo database involved.
            return request.redirect(
                f"http://127.0.0.1:8070/site/{dbname}/", local=False
            )
        if dbname in trials:
            entry = trials[dbname]
            apps = entry.get("apps", "") if isinstance(entry, dict) else ""
            target = f"http://{dbname}.localhost:8070/demo/enter?domain={dbname}"
            if apps:
                target += f"&apps={apps}"
            # The trial owner (logged in here with the creation email)
            # enters without a second login, like odoo.com Connect.
            key = entry.get("enter_key", "") if isinstance(entry, dict) else ""
            owner = entry.get("email", "") if isinstance(entry, dict) else ""
            user = request.env.user
            if (
                key
                and owner
                and user
                and not user._is_public()
                and (user.email or "").strip().lower() == owner
            ):
                target += f"&key={key}"
            return request.redirect(target, local=False)
        if dbname == "odoo":
            if request.session.db == "odoo" and request.session.uid:
                return request.redirect("/odoo")
            return request.redirect("/web/login")
        # Any other local DB: open it on the demo server (8070) like the
        # built-in demo/PC databases. The demo backend signs in without a
        # password prompt.
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", dbname or ""):
            return request.redirect(
                f"http://127.0.0.1:8070/demo/backend/{dbname}", local=False
            )
        return request.not_found()

    @http.route("/my/databases", type="http", auth="public", website=True, multilang=False)
    def my_databases(self, **kw):
        """Exact odoo.com page shell with rows for this PC's real databases."""
        from odoo.tools import config

        try:
            body, ctype = get_mirror_page(
                "/my/databases", "", request.httprequest.url_root
            )
            html = body.decode("utf-8", errors="replace")
        except Exception:
            return request.render(
                "odoo_com_my.portal_mirror_help",
                {"odoo_login_url": f"{_ODOO_ORIGIN}/web/login"},
            )

        ports = {"odoo": 8069, "odoo_demo": 8070, "odoopc": 8081}
        # Show Odoo databases/sites only: hide PostgreSQL system DBs,
        # templates and the trial template used for cloning. Created trials
        # (registry) and standalone sites are included automatically.
        hidden = {"postgres", "template0", "template1", "trial_template"}

        # A trial database is visible only to the user who created it.
        registry = {}
        try:
            with open(
                config["data_dir"] + "/trial_registry.json", encoding="utf-8-sig"
            ) as f:
                registry = json.load(f)
        except (OSError, ValueError):
            pass
        user = request.env.user
        identity = {
            (user.email or "").strip().lower(),
            (user.login or "").strip().lower(),
        }
        identity.discard("")
        try:
            import psycopg2

            conn = psycopg2.connect(
                host=config["db_host"] or "127.0.0.1",
                port=config["db_port"] or 5432,
                user=config["db_user"] or "odoo",
                password=config["db_password"] or "1234",
                dbname="postgres",
            )
            cur = conn.cursor()
            cur.execute("SELECT datname FROM pg_database WHERE datistemplate = false")
            existing = {row[0] for row in cur.fetchall()}
            conn.close()
        except Exception:
            existing = set(ports)
        # From-scratch trials are static folders, not PostgreSQL databases,
        # but they still show up in My Databases like any other site.
        try:
            existing |= {
                name
                for name, entry in registry.items()
                if isinstance(entry, dict)
                and entry.get("kind") == "standalone"
                and os.path.isfile(
                    os.path.join(
                        config["data_dir"], "standalone", name, "index.html"
                    )
                )
            }
        except Exception:
            pass
        rows = []
        for dbname in sorted(existing - hidden):
            entry = registry.get(dbname)
            owner = ""
            if isinstance(entry, dict):
                owner = (entry.get("email") or "").strip().lower()
            elif isinstance(entry, str):
                owner = ""
            # Each user sees only their own databases. Databases with no recorded
            # owner are treated as Moiz's (admin databases were transferred).
            if not owner:
                owner = "moiz@inoviotech.com"
            if identity and owner not in identity:
                continue
            if not identity:
                continue
            if dbname in ports:
                label = f"127.0.0.1:{ports[dbname]}"
            else:
                label = f"{dbname}.localhost:8070"
            connect = f"/my/databases/connect/{dbname}"
            rows.append(f"""<tr class="filler-row" style="height: 0px"></tr>
<tr class="oe_database_row oe_database_level0">
<td class="o_database_col_sm pe-0"></td>
<td class="ps-0">
<div class="oe_database_information" style="height: calc(82px - 0.6rem)">
<div class="btn-group dropend o_database_toggle d-none d-lg-inline-flex">
<button type="button" class="btn dropdown-toggle o_database_action px-0 py-1" data-bs-toggle="dropdown"><strong>{dbname}</strong> <i class="fa fa-fw fa-gear"></i></button>
<ul class="dropdown-menu shadow">
<li><a class="dropdown-item" href="#" onclick="return false"><i class="fa fa-globe me-1"></i> Domain Names</a></li>
<li><a class="dropdown-item" href="#" onclick="return false"><i class="fa fa-tags me-1"></i> Tags</a></li>
<li class="dropdown-divider mb-1"></li>
<li role="presentation"><div class="dropdown-header"><span class="ms-1 mb-1 badge bg-secondary">20.0</span><span class="ms-1 badge text-bg-warning">Trial</span></div></li>
<li><a class="dropdown-item" href="#" onclick="this.closest('tr').style.display='none';return false"><i class="fa fa-eye-slash me-1"></i> Hide</a></li>
<li><a class="dropdown-item" href="{connect}" target="_blank"><i class="fa fa-gears me-1"></i> Manage</a></li>
<li class="dropdown-divider mb-1"></li>
<li><a class="dropdown-item oe_db_delete text-danger" href="http://127.0.0.1:8070/demo/drop?domain={dbname}" data-domain="{dbname}"><i class="fa fa-trash me-1"></i> Delete</a></li>
</ul>
</div>
<div style="padding-right: 0.855em" class="d-inline-block d-lg-none btn text-nowrap o_database_action o_database_toggle ps-0"><strong>{dbname}</strong> <i class="fa fa-fw"></i></div>
<br>
<b class="text-muted small">{label}</b>
</div>
</td>
<td class="text-start o_database_col_sm"></td>
<td class="o_database_col_sm d-none d-lg-table-cell">
<img class="o_database_logo" src="/mirror-asset?u=https%3A%2F%2Fodoocdn.com%2Fweb%2Fimage%2Fwebsite%2F1%2Flogo%3Funique%3De00425c" loading="lazy" alt=""/>
</td>
<td class="text-end o_database_col_sm">
<form class="oe_connect_form" method="GET" action="{connect}">
<a class="oe_connect btn btn-primary" href="{connect}"> Connect <i class="fa fa-chevron-right ms-1"></i></a>
</form>
</td>
</tr>""")
        rows.append('<tr class="filler-row" style="height: 0px"></tr>')
        if not any("oe_database_row" in r for r in rows):
            table = (
                '<div class="odoo-oe-databases"><div class="o_view_nocontent">'
                '<div class="o_nocontent_help">'
                '<p class="o_view_nocontent_smiling_face">'
                'There is no online database linked to this account!</p>'
                '<p> Create one with the <b>Create</b> button above.</p>'
                '</div></div></div>'
            )
        else:
            table = (
            '<div class="odoo-oe-databases"><div class="o_database_table_container">'
            '<table class="table table-sm odoo-oe-databases-table"><thead><tr>'
            '<th class="o_database_col_sm"></th>'
            '<th class="ps-0" width="100%"></th>'
            '<th class="o_database_col_sm"></th>'
            '<th class="d-none d-lg-table-cell"></th>'
            '<th class="o_database_col_sm"></th>'
            '</tr></thead><tbody>' + "\n".join(rows)
            + '</tbody><tfoot><th colspan="4"></th></tfoot></table></div></div>'
        )
        manager = (
            '<style>.odoo-oe-database-manager{margin-top:60px}'
            '.odoo-oe-database-manager-header{display:flex!important;'
            'align-items:center!important;padding-left:20px}'
            '.odoo-oe-database-manager-header .trial_link{margin:0!important}'
            '.oe_database_information{overflow:visible!important}'
            '.o_database_toggle .dropdown-menu{overflow:visible!important;'
            'max-height:none!important;z-index:1050!important}'
            '.odoo-oe-databases,.o_database_table_container{overflow:visible!important}'
            # The mirrored odoo.com shell pins the page to 100vh with
            # overflow:hidden, which clips the list once there are more
            # databases than fit on screen. Let the page grow and scroll
            # normally so every database row stays reachable.
            'html,body{height:auto!important;min-height:100vh!important;'
            'overflow-y:auto!important;overflow-x:hidden!important}'
            '#wrapwrap{height:auto!important;min-height:100vh!important;'
            'overflow:visible!important}'
            '.oe_database_row:has(.dropdown-menu.show){position:relative;z-index:1050}'
            '.oe_database_row td:has(.dropdown-menu.show){overflow:visible!important;'
            'z-index:1050!important}'
            '</style>'
            '<div class="odoo-oe-database-manager">'
            '<div class="odoo-oe-database-manager-header">'
            '<h3 class="mt-2">Databases</h3>'
            '<a href="/trial" class="btn btn-primary ms-5 px-4">Create</a>'
            '<div class="flex-grow-1"></div></div>' + table + '</div>'
        )
        html = re.sub(
            r'<owl-component name="openerp_enterprise\.database_manager"[^>]*>'
            r'.*?</owl-component>',
            manager,
            html,
            count=1,
            flags=re.S,
        )
        user = request.env.user
        if user and not user._is_public():
            html = show_local_user(html.encode("utf-8")).decode("utf-8")
        html = inject_local_csrf(html.encode("utf-8"), request.csrf_token()).decode("utf-8")
        html = _inject_livechat_shim(html, request.httprequest.url_root)
        return request.make_response(
            html.encode("utf-8"),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    @http.route(["/my/counters"], type="jsonrpc", auth="user", website=True, readonly=True)
    def counters(self, counters, **kw):
        # odoo.com's portal script sends either a name→category dict or a list of names.
        # Community's implementation only accepts a dict and crashes on a list.
        if isinstance(counters, list):
            counters = {name: False for name in counters}
        elif not isinstance(counters, dict):
            counters = {}
        if _read_cookies_configured() and read_odoo_com_cookie_header():
            try:
                payload = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "method": "call",
                        "params": {"counters": counters, **kw},
                        "id": 1,
                    }
                ).encode()
                raw = proxy_jsonrpc("/my/counters", payload, timeout=6.0)
                result = json.loads(raw.decode()).get("result")
                if isinstance(result, dict):
                    return result
            except Exception:
                _logger.exception("odoo.com /my/counters failed")
        return super().counters(counters, **kw)


def _slice_div(html: str, start: int) -> str:
    """Return the <div> that begins at start, including its closing tag."""
    depth = 0
    i = start
    while i < len(html):
        open_at = html.find("<div", i)
        close_at = html.find("</div>", i)
        if close_at < 0:
            return html[start:]
        if open_at != -1 and open_at < close_at:
            depth += 1
            i = open_at + 4
            continue
        depth -= 1
        i = close_at + len("</div>")
        if depth == 0:
            return html[start:i]
    return html[start:]


def _div_with_class(html: str, class_name: str) -> tuple[int, str]:
    token = f'class="{class_name}'
    idx = 0
    while True:
        found = html.find(token, idx)
        if found < 0:
            token2 = f"class='{class_name}"
            found = html.find(token2, idx)
        if found < 0:
            return -1, ""
        start = html.rfind("<div", 0, found)
        if start < 0:
            return -1, ""
        opening_end = html.find(">", start)
        if class_name in html[start : opening_end + 1]:
            return start, _slice_div(html, start)
        idx = found + len(class_name)


def _slice_tag(html: str, start: int, tag: str) -> str:
    open_token = f"<{tag}"
    close_token = f"</{tag}>"
    depth = 0
    i = start
    while i < len(html):
        open_at = html.find(open_token, i)
        close_at = html.find(close_token, i)
        if close_at < 0:
            return html[start:]
        if open_at != -1 and open_at < close_at:
            depth += 1
            i = open_at + len(open_token)
            continue
        depth -= 1
        i = close_at + len(close_token)
        if depth == 0:
            return html[start:i]
    return html[start:]


def _element_with_class(html: str, tag: str, class_name: str) -> tuple[int, str]:
    token = f'class="{class_name}'
    idx = 0
    open_token = f"<{tag}"
    while True:
        found = html.find(token, idx)
        if found < 0:
            token2 = f"class='{class_name}"
            found = html.find(token2, idx)
        if found < 0:
            return -1, ""
        start = html.rfind(open_token, 0, found)
        if start < 0:
            return -1, ""
        opening_end = html.find(">", start)
        if class_name in html[start : opening_end + 1]:
            return start, _slice_tag(html, start, tag)
        idx = found + len(class_name)


def _page_head(back: str, title: str) -> str:
    safe = title.replace("&", "&amp;").replace("<", "")
    return (
        '<div class="d-flex gap-2 my-3">'
        f'<a href="{back}" title="Go Back" class="btn btn-light px-2">'
        '<i class="oi" data-icon="chevron_backward"></i></a>'
        f'<h3 class="my-0">{safe}</h3></div>'
    )


def _embed_in_column(shell: str, inner: str, title: str) -> str:
    if not inner:
        return ""
    inner = re.sub(r'\sdata-oe-[a-z-]+="[^"]*"', "", inner)
    column_at, column = _div_with_class(shell, "o_portal_content")
    if column_at < 0:
        return ""
    opening_end = column.find(">")
    opening = column[: opening_end + 1]
    merged = shell[:column_at] + opening + inner + "</div>" + shell[column_at + len(column) :]
    safe = title.replace("&", "&amp;").replace("<", "")
    return re.sub(r"<title>.*?</title>", f"<title>{safe} | Odoo</title>", merged, count=1)


def _embed_in_portal_wrap(shell: str, inner: str, title: str) -> str:
    """Replace the account home with one portal page, keeping the odoo.com header and footer."""
    if not inner:
        return ""
    inner = re.sub(r'\sdata-oe-[a-z-]+="[^"]*"', "", inner)
    start, wrap = _div_with_class(shell, "o_portal_wrap")
    if start < 0:
        return ""
    opening_end = wrap.find(">")
    opening = wrap[: opening_end + 1]
    body = opening + '<div class="container pt-3 pb-5">' + inner + "</div></div>"
    merged = shell[:start] + body + shell[start + len(wrap) :]
    safe = title.replace("&", "&amp;").replace("<", "")
    return re.sub(r"<title>.*?</title>", f"<title>{safe} | Odoo</title>", merged, count=1)


# Community portal icons are Material Symbols (`data-icon`). The odoo.com shell
# draws the older icon font, which only shows `.oi-*` and `.fa` classes.
_ICON_CLASS = {
    "add": "oi oi-plus",
    "edit": "fa fa-fw fa-pencil",
    "delete": "fa fa-trash",
    "chevron_backward": "oi oi-chevron-left",
    "chevron_forward": "oi oi-chevron-right",
    "visibility": "fa fa-eye",
    "info": "fa fa-fw o_button_icon fa-info-circle",
    "warning": "fa fa-warning",
    "keyboard_arrow_left": "fw-light fa fa-angle-left",
    "keyboard_arrow_right": "fw-light fa fa-angle-right",
    "home": "fa fa-home",
    "check_circle": "fa fa-check-circle",
}
_ICON_KEEP = ("text-danger", "text-success", "me-1", "me-2", "ms-1", "ms-2")
_I_ICON = re.compile(r"<i\b([^>]*?)\bdata-icon=\"([^\"]+)\"([^>]*)>(\s*</i>)?", re.I)


def _rewrite_icons(html: str) -> str:
    def repl(match):
        before, icon, after, _close = match.groups()
        attrs = f"{before}{after}"
        class_match = re.search(r'class="([^"]*)"', attrs)
        old = class_match.group(1).split() if class_match else []
        mapped = _ICON_CLASS.get(icon)
        if not mapped:
            return match.group(0)
        if icon == "warning" and "text-danger" in old:
            mapped = "fa fa-exclamation-triangle"
        classes = mapped.split()
        for token in old:
            if token not in _ICON_KEEP or token in classes:
                continue
            if token == "me-1" and icon == "add":
                if "me-2" not in classes:
                    classes.append("me-2")
                continue
            classes.append(token)
        if icon == "add" and "me-2" not in classes:
            classes.append("me-2")
        rest = re.sub(r'\sclass="[^"]*"', "", attrs)
        rest = re.sub(r"\s*/\s*$", "", rest).strip()
        extra = f" {rest}" if rest else ""
        return f'<i class="{" ".join(classes)}"{extra}></i>'

    return _I_ICON.sub(repl, html)


def _set_open_tag_class(html: str, pattern: str, class_value: str) -> str:
    match = re.search(pattern, html)
    if not match:
        return html
    tag = match.group(0)
    if re.search(r"\sclass=", tag):
        tag = re.sub(r'\sclass="[^"]*"', f' class="{class_value}"', tag, count=1)
    else:
        tag = tag[:-1] + f' class="{class_value}">'
    return html[: match.start()] + tag + html[match.end() :]


def _breadcrumb_block(items_html: str) -> str:
    return (
        '<div class="o_portal container mt-3">'
        '<div class="d-flex justify-content-between align-items-center flex-wrap">'
        '<ol class="o_portal_submenu breadcrumb mb-0 flex-grow-1 px-0">'
        '<li class="breadcrumb-item ms-1">'
        '<a href="/my/home" aria-label="Home" title="Home"><i class="fa fa-home"></i></a></li>'
        f"{items_html}</ol></div></div>"
    )


def _graft_portal_page(
    shell: str,
    local: str,
    title: str,
    body_class: str = "",
    wrap_class: str = "",
    breadcrumb: str = "",
) -> str:
    """Put the real portal page into the odoo.com document."""
    local = _rewrite_icons(local)
    _start, local_wrap = _div_with_class(local, "o_portal_wrap")
    shell_at, shell_wrap = _div_with_class(shell, "o_portal_wrap")
    if not local_wrap or shell_at < 0:
        return ""
    local_wrap = re.sub(r'\sdata-oe-[a-z-]+="[^"]*"', "", local_wrap)
    if breadcrumb:
        local_wrap = _breadcrumb_block(breadcrumb) + local_wrap
    merged = shell[:shell_at] + local_wrap + shell[shell_at + len(shell_wrap) :]
    if body_class:
        merged = _set_open_tag_class(merged, r"<body[^>]*>", body_class)
    else:
        local_body = re.search(r"<body[^>]*>", local)
        shell_body = re.search(r"<body[^>]*>", merged)
        if local_body and shell_body:
            merged = merged.replace(shell_body.group(0), local_body.group(0), 1)
    if wrap_class:
        merged = _set_open_tag_class(merged, r'<div id="wrapwrap"[^>]*>', wrap_class)
    else:
        local_wrapwrap = re.search(r'<div id="wrapwrap"[^>]*>', local)
        shell_wrapwrap = re.search(r'<div id="wrapwrap"[^>]*>', merged)
        if local_wrapwrap and shell_wrapwrap:
            merged = merged.replace(shell_wrapwrap.group(0), local_wrapwrap.group(0), 1)
    safe = title.replace("&", "&amp;").replace("<", "")
    return re.sub(r"<title>.*?</title>", f"<title>{safe} | Odoo</title>", merged, count=1)


def _affiliation_links() -> list[dict]:
    user = request.env.user
    root = request.httprequest.url_root.rstrip("/")
    trackers = request.env["link.tracker"].sudo().search(
        [("label", "=like", f"odoo-com-affiliate:{user.id}:%")],
        order="id desc",
    )
    links = []
    for tracker in trackers:
        code = tracker.code or ""
        links.append({
            "code": code,
            "url": tracker.url,
            "count": tracker.count,
            "short_url": f"{root}/r/{code}" if code else "",
        })
    return links


def _read_cookies_configured() -> bool:
    from pathlib import Path

    raw = Path("/tmp/odoo-com-cookies.txt")
    if not raw.is_file():
        return False
    text = raw.read_text().strip()
    return bool(text) and "session_id=" in text


def _odoo_com_shell() -> str:
    """Return the captured, logged-in odoo.com account page as the site shell.

    It contains odoo.com's exact header (with My Account menu), mega-nav,
    footer and odoocdn.com assets.  Used when the live /my mirror is
    unavailable (this PC has no odoo.com session cookie).
    """
    from pathlib import Path

    shell_file = Path(__file__).resolve().parent.parent / "data" / "portal_shell.html"
    try:
        raw = shell_file.read_bytes()
    except OSError:
        return ""
    try:
        raw = rewrite_html(raw, request.httprequest.url_root)
    except Exception:
        pass
    return raw.decode("utf-8", errors="replace")


def _odoo_portal_shell() -> str:
    """odoo.com shell with an empty portal wrap ready for local content."""
    shell = _odoo_com_shell()
    if not shell:
        return ""
    return re.sub(
        r"<main\b[^>]*>.*?</main>",
        '<main class=""><div class="o_portal_wrap"></div></main>',
        shell,
        count=1,
        flags=re.S | re.I,
    )


def _portal_shell() -> str:
    """Prefer the live /my mirror; otherwise use the exact odoo.com shell."""
    try:
        shell, _ctype = get_mirror_page("/my", "", request.httprequest.url_root)
        text = shell.decode("utf-8", errors="replace")
        if "o_portal_wrap" in text:
            return text
    except Exception:
        pass
    return _odoo_portal_shell()
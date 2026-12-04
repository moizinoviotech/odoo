import hashlib
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_logger = logging.getLogger(__name__)

_ODOO_ORIGIN = "https://www.odoo.com"
_CDN_ORIGINS = ("https://odoocdn.com/", "https://download.odoocdn.com/")
_CDN_ORIGIN = "https://odoocdn.com"
_CACHE_ROOT = Path(__file__).resolve().parent.parent / "data" / "mirror_cache"
# Exact pages captured from the real logged-in odoo.com through Chrome DevTools.
_PAGES_ROOT = Path(__file__).resolve().parent.parent / "data" / "pages"

# Static files and images live on the CDN. APIs stay on this host and are proxied.
_ASSET_PREFIXES = (
    "/web/assets/",
    "/web/static/",
    "/web/image/",
    "/web/content/",
    "/openerp_website/",
    "/html_editor/shape/",
    "/html_editor/static/",
    "/base/static/",
    "/mail/static/",
)

# First URL segment of public odoo.com pages served from this server.
_MIRROR_PREFIXES = (
    "aboutus",
    "acceptable-use",
    "accounting-firms",
    "affiliate",
    "ai-compliance",
    "all-industries",
    "app",
    "apps",
    "appointment",
    "become-a-partner",
    "blog",
    "book",
    "buy",
    "cloud-sla",
    "contactus",
    "customers",
    "documentation",
    "download",
    "education",
    "event",
    "events",
    "forum",
    "gdpr",
    "help",
    "help-form",
    "hosting",
    "industries",
    "jobs",
    "knowledge",
    "legal",
    "odoo-sh",
    "odoo-10-release-notes",
    "odoo-11-release-notes",
    "odoo-12-release-notes",
    "odoo-13-release-notes",
    "odoo-14-release-notes",
    "odoo-15-release-notes",
    "odoo-16-release-notes",
    "odoo-17-release-notes",
    "odoo-18-release-notes",
    "odoo-19-release-notes",
    "odoo-20-release-notes",
    "page",
    "partners",
    "pricing",
    "pricing-configurator",
    "pricing-packs",
    "privacy",
    "profile",
    "r",
    "s",
    "schedule-a-meeting",
    "schedule-a-meeting-partner",
    "security",
    "security-report",
    "services",
    "shop",
    "slides",
    "terms",
    "training-events",
    "trial",
    "trust-center",
    "upgrade",
    "website-builder-showcase",
)

# odoo.com language prefixes (homepage hreflang targets).
_MIRROR_LANGS = (
    "ar",
    "ca_ES",
    "cs_CZ",
    "da_DK",
    "de_DE",
    "en_US",
    "es",
    "es_ES",
    "fi_FI",
    "fr_FR",
    "hi_IN",
    "id_ID",
    "it_IT",
    "ja_JP",
    "ko_KR",
    "lt_LT",
    "nl_NL",
    "pl_PL",
    "pt_BR",
    "pt_PT",
    "ro_RO",
    "ru_RU",
    "sk_SK",
    "sl_SI",
    "sv_SE",
    "th_TH",
    "tr_TR",
    "uk_UA",
    "vi_VN",
    "zh_CN",
    "zh_TW",
)

_ODOO_HOSTS = {"www.odoo.com", "odoo.com"}


class UpstreamRedirect(Exception):
    """odoo.com sent the browser to a different host (docs, etc.)."""

    def __init__(self, location: str):
        super().__init__(location)
        self.location = location


def mirror_route_paths() -> list[str]:
    routes = []
    for prefix in (*_MIRROR_PREFIXES, *_MIRROR_LANGS):
        routes.append(f"/{prefix}")
        routes.append(f"/{prefix}/<path:subpath>")
    return routes

_LOCAL_ONLY_PREFIXES = (
    "web",
    "odoo",
    "json",
    "websocket",
    "bus",
    "longpolling",
    "mirror-asset",
    "website",
    "mail",
    "payment",
)


_COOKIE_PATH = Path("/tmp/odoo-com-cookies.txt")

_ACCOUNT_TILES = (
    "Your Invoices",
    "Your Orders",
    "Affiliation Program",
    "Addresses",
    "Connection & Security",
)


def read_odoo_com_cookie_header() -> str:
    return _read_cookie_header()


_LIVECHAT_SHIM = "/odoo_com_my/static/src/js/livechat_cors_shim.js"
_LIVE_SUPPORT = "/odoo_com_my/static/src/js/live_support.js"


_LIVECHAT_SERVER_RE = re.compile(
    r"(serverUrl\s*:\s*[\"'])(?:https://www\.odoo\.com|https://odoo\.com)([\"'])",
    re.IGNORECASE,
)
_LIVECHAT_CHANNEL_RE = re.compile(
    r"(livechatData[\"']?\s*:\s*\{[^}]*?[\"']?channel_id[\"']?\s*:\s*)\d+",
    re.IGNORECASE | re.DOTALL,
)
_LIVECHAT_CANLOAD_RE = re.compile(
    r"(can_load_livechat\s*:\s*)true", re.IGNORECASE
)


def _rewrite_livechat_local(html: str, base: str) -> str:
    """Point mirrored odoo.com live chat at this local Odoo server."""
    local_base = base.rstrip("/")
    html = _LIVECHAT_SERVER_RE.sub(
        lambda match: match.group(1) + local_base + match.group(2), html
    )
    # The mirrored page ships odoo.com's channel id; the local
    # im_livechat.im_livechat_channel_data "Support" channel is id 1.
    html = _LIVECHAT_CHANNEL_RE.sub(lambda match: match.group(1) + "1", html, count=1)
    # This clone ships its own self-contained live support widget
    # (live_support.js). Keep odoo.com's native livechat bundle from starting
    # a second session against the local mail routes; it used to log
    # /mail/data 404s and could remove its own button after a moment.
    html = _LIVECHAT_CANLOAD_RE.sub(
        lambda match: match.group(1) + "false", html, count=1
    )
    return html


# Minimal local livechat session info for custom/standalone Odoo pages that
# do not use website_livechat's im_livechat.loader. The full page-specific
# options from website_livechat/im_livechat win if already present.
_LIVECHAT_BOOTSTRAP = """
<script>
(function () {
    window.odoo = window.odoo || {};
    window.odoo.__session_info__ = window.odoo.__session_info__ || {};
    var info = window.odoo.__session_info__;
    info.livechatData = info.livechatData || {};
    info.livechatData.can_load_livechat = false;
    info.livechatData.serverUrl = location.origin;
    info.livechatData.channel_id = 1;
    info.livechatData.options = info.livechatData.options || {};
    info.livechatData.options.channel_id = 1;
    info.livechatData.options.button_text = info.livechatData.options.button_text || "Chat with a human!";
    info.livechatData.options.default_message = info.livechatData.options.default_message || "Welcome to Odoo. How can I help you today?";
    info.livechatData.options.channel_name = info.livechatData.options.channel_name || "Odoo Support";
    info.livechatData.options.review_link = false;
    info.livechatData.options.default_username = info.livechatData.options.default_username || "Visitor";
})();
</script>
"""


def _inject_livechat_shim(html: str, base: str) -> str:
    """Use the local Odoo im_livechat server on EVERY mirrored/custom page."""
    local_base = base.rstrip("/")
    if "livechatData" not in html or "can_load_livechat" not in html:
        marker = '<script id="web.layout.odooscript"'
        if marker in html:
            html = html.replace(marker, _LIVECHAT_BOOTSTRAP + "\n        " + marker, 1)
        else:
            head = re.search(r"<head[^>]*>", html, re.IGNORECASE)
            if head:
                pos = head.end()
                html = html[:pos] + "\n        " + _LIVECHAT_BOOTSTRAP + html[pos:]
            else:
                html = _LIVECHAT_BOOTSTRAP + html
    html = _rewrite_livechat_local(html, base)
    if "livechat_cors_shim" not in html:
        tag = (
            f'<script type="text/javascript" src="{local_base}{_LIVECHAT_SHIM}"></script>'
        )
        marker = '<script id="web.layout.odooscript"'
        if marker in html:
            html = html.replace(marker, tag + "\n        " + marker, 1)
        else:
            head = re.search(r"<head[^>]*>", html, re.IGNORECASE)
            if head:
                pos = head.end()
                html = html[:pos] + "\n        " + tag + html[pos:]
            else:
                html = tag + html
    # Odoo-style live support chat (OpenAI backed). Self-contained shadow-DOM
    # widget, so the mirrored odoo.com bundles cannot remove it or clash with
    # it (the old local assets_embed.js registered duplicate Owl services).
    if "live_support.js" not in html:
        support = (
            f'<script defer="defer" type="text/javascript" '
            f'src="{local_base}{_LIVE_SUPPORT}"></script>'
        )
        if "</body>" in html:
            html = html.replace("</body>", support + "</body>", 1)
        else:
            html += support
    return html


def _div_end(html: str, start: int) -> int:
    depth = 0
    i = start
    while i < len(html):
        open_at = html.find("<div", i)
        close_at = html.find("</div>", i)
        if close_at < 0:
            return -1
        if open_at != -1 and open_at < close_at:
            depth += 1
            i = open_at + 4
            continue
        depth -= 1
        i = close_at + len("</div>")
        if depth == 0:
            return i
    return -1


def _drop_portal_cards(html: str, titles: tuple[str, ...]) -> str:
    """Remove account cards that are not part of the odoo.com /my page."""
    for title in titles:
        needle = f">{title}</h5>"
        while True:
            idx = html.find(needle)
            if idx < 0:
                break
            marker = html.rfind("o_portal_index_card", 0, idx)
            if marker < 0:
                break
            start = html.rfind("<div", 0, marker)
            end = _div_end(html, start) if start >= 0 else -1
            if start < 0 or end <= start:
                break
            html = html[:start] + html[end:]
    return html


def _prepare_account_home(html: str) -> str:
    html = _drop_portal_cards(html, ("Invoices to pay",))
    return _reveal_account_tiles(html)


def _reveal_account_tiles(html: str) -> str:
    """Show the main odoo.com /my tiles immediately (do not wait on /my/counters)."""
    for title in _ACCOUNT_TILES:
        idx = html.find(title)
        while idx != -1:
            start = html.rfind("<div", 0, idx)
            if start == -1:
                break
            end = html.find(">", start)
            if end == -1:
                break
            opening = html[start : end + 1]
            if "o_portal_index_card" in opening and "d-none" in opening:
                opening = re.sub(
                    r"(\bo_portal_index_card)\s+d-none\b",
                    r"\1",
                    opening,
                )
                html = html[:start] + opening + html[end + 1 :]
            idx = html.find(title, idx + len(title))
    html = re.sub(
        r'(<div class=")o_portal_doc_spinner',
        r"\1o_portal_doc_spinner d-none ",
        html,
        count=1,
    )
    return html


def portal_mirror_allowed(path: str) -> bool:
    return path == "/my" or path.startswith("/my/")


def mirror_path_allowed(path: str) -> bool:
    path = path or "/"
    if path == "/" or path == "":
        return True
    if portal_mirror_allowed(path):
        return True
    stripped = path.lstrip("/")
    first = stripped.split("/", 1)[0]
    if first in _LOCAL_ONLY_PREFIXES:
        return False
    if first in _MIRROR_LANGS and "/" in stripped:
        rest = stripped.split("/", 1)[1]
        nested = rest.split("/", 1)[0]
        if nested in _LOCAL_ONLY_PREFIXES:
            return False
    return first in _MIRROR_PREFIXES or first in _MIRROR_LANGS


def _cache_key(path: str, query: str) -> str:
    raw = f"{path}?{query}" if query else path
    return hashlib.sha256(raw.encode()).hexdigest()


def _cache_file(path: str, query: str) -> Path:
    return _CACHE_ROOT / _cache_key(path, query)


def _read_cookie_header() -> str:
    if _COOKIE_PATH.is_file():
        return _COOKIE_PATH.read_text().strip()
    return ""


def fetch_upstream(path: str, query: str = "") -> tuple[bytes, str]:
    path = path if path.startswith("/") else f"/{path}"
    url = _ODOO_ORIGIN + path
    if query:
        url = f"{url}?{query}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": _read_cookie_header(),
    }
    for _hop in range(6):
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "text/html; charset=utf-8")
                return body, ctype
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 303, 307, 308):
                raise
            loc = urllib.parse.urljoin(url, exc.headers.get("Location") or "")
            host = urllib.parse.urlparse(loc).netloc
            if host not in _ODOO_HOSTS:
                raise UpstreamRedirect(loc) from exc
            url = loc
    raise UpstreamRedirect(url)


def _asset_url(path: str) -> str:
    """Keep images and bundles on the CDN the live site uses."""
    return f"{_CDN_ORIGIN}{path}"


def rewrite_path(path: str, base_url: str) -> str:
    if not path.startswith("/"):
        return path
    if path.startswith(_ASSET_PREFIXES):
        return _asset_url(path)
    return f"{base_url.rstrip('/')}{path}"


def _upgrade_cdn_protocol(html: str) -> str:
    """Turn //odoocdn.com and //download.odoocdn.com into https, including JSON blobs."""
    return re.sub(
        r"(?<!:)//((?:download\.)?odoocdn\.com)",
        r"https://\1",
        html,
    )


def _rewrite_srcset_value(val: str, base_url: str) -> str:
    parts = []
    for piece in val.split(","):
        piece = piece.strip()
        if not piece:
            continue
        url, _, rest = piece.partition(" ")
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = rewrite_path(url, base_url)
        parts.append(url if not rest else f"{url} {rest}")
    return ", ".join(parts)


def _rewrite_extra_media(html: str, base_url: str) -> str:
    """srcset, poster, and CSS url() are resolved against this host unless rewritten."""

    def srcset(match: re.Match) -> str:
        return f'srcset="{_rewrite_srcset_value(match.group(1), base_url)}"'

    html = re.sub(r'\bsrcset="([^"]*)"', srcset, html)

    def poster(match: re.Match) -> str:
        val = match.group(1)
        if val.startswith("//"):
            val = "https:" + val
        elif val.startswith("/"):
            val = rewrite_path(val, base_url)
        else:
            return match.group(0)
        return f'poster="{val}"'

    html = re.sub(r'\bposter="([^"]*)"', poster, html)

    def css_url(match: re.Match) -> str:
        raw = match.group(2) if match.group(2) is not None else match.group(4)
        if raw.startswith("//"):
            url = "https:" + raw
        elif raw.startswith("/"):
            url = rewrite_path(raw, base_url)
        else:
            return match.group(0)
        return f"url('{url}')"

    html = re.sub(
        r"url\(\s*((?:&#39;|&#34;|'|\"))((?://|/)[^)]*?)(\1)\s*\)"
        r"|url\(\s*((?://|/)[^)\s'\"]+)\s*\)",
        css_url,
        html,
        flags=re.IGNORECASE,
    )
    return html


_HEADER_ALIGN_CSS = (
    "<style data-odoo-align>"
    # Some captured pages (e.g. appointment) load a CSS bundle without the
    # FontAwesome rules, so the injected profile glyph renders as 0x0. Carry
    # the font and glyph with the icon itself on every page.
    "@font-face{font-family:'FontAwesome';"
    "src:url('/mirror-asset?u=https%3A//odoocdn.com/web/assets/1/0f8a7f3/web.fontawesome.min.woff2') format('woff2'),"
    "url('/mirror-asset?u=https%3A//odoocdn.com/web/assets/1/01be684/web.fontawesome.min.woff') format('woff');"
    "font-weight:normal;font-style:normal;font-display:block}"
    ".o_header_buttons>.nav-item.dropdown>a.dropdown-toggle.nav-link i.fa{"
    "display:inline-block!important;font-style:normal!important;font-variant:normal!important;"
    "text-transform:none!important;font-family:'FontAwesome'!important;"
    "font-size:14px!important;line-height:1!important;-webkit-font-smoothing:antialiased}"
    ".o_header_buttons>.nav-item.dropdown>a.dropdown-toggle.nav-link i.fa-user-circle-o::before{"
    "content:'\\f2be'}"
    ".o_header_buttons>.nav-item.dropdown>a.dropdown-toggle.nav-link{"
    "display:flex!important;align-items:center!important;justify-content:center!important;"
    "width:44px!important;height:60px!important;padding:0!important;margin:0!important}"
    ".o_main_header .o_header_buttons>.nav-item:not(.d-none),"
    ".o_main_header .o_header_buttons .nav-item:not(.d-none){"
    "display:flex!important;align-items:center!important;height:60px!important;"
    "}"
    ".o_main_header .o_header_buttons .trial_link{margin:0!important;}"
    ".o_main_header .o_wsale_my_cart{display:none!important;}"
    "</style>"
)


def _align_header_buttons(html: str) -> str:
    """Keep the header's Try it free / sign-in buttons vertically centered."""
    if "</head>" not in html or "data-odoo-align" in html:
        return html
    return html.replace("</head>", _HEADER_ALIGN_CSS + "</head>", 1)


def rewrite_html(body: bytes, base_url: str) -> bytes:
    try:
        html = body.decode("utf-8")
    except UnicodeDecodeError:
        html = body.decode("utf-8", errors="replace")

    base = base_url.rstrip("/")
    html = _upgrade_cdn_protocol(html)

    def rewrite_one_path(path: str) -> str:
        return rewrite_path(path, base)

    def attr_replacer(attr: str, text: str) -> str:
        def _one(match: re.Match) -> str:
            val = match.group(1)
            if val.startswith(("http://", "https://", "data:", "mailto:", "tel:", "#", "javascript:")):
                # Some captured pages link the bare origin (https://odoo.com/x)
                # instead of www; rewrite both to this mirror.
                for origin in (_ODOO_ORIGIN, "https://odoo.com"):
                    if val.startswith(f"{origin}/") and not any(
                        val.startswith(f"{origin}{p}") for p in _ASSET_PREFIXES
                    ):
                        return f'{attr}="{base}{val[len(origin):]}"'
                # Serve CDN assets through the local proxy so the mirror
                # works like odoocdn.com itself (and survives offline).
                if attr in ("src", "href") and val.startswith(_CDN_ORIGINS):
                    from urllib.parse import quote

                    return f'{attr}="{base}/mirror-asset?u={quote(val, safe="")}"'
                return match.group(0)
            if val.startswith("//"):
                return f'{attr}="https:{val}"'
            if val.startswith("/"):
                return f'{attr}="{rewrite_one_path(val)}"'
            return match.group(0)

        return re.sub(rf'\b{attr}="([^"]*)"', _one, text)

    html = attr_replacer("href", html)
    html = attr_replacer("src", html)
    html = attr_replacer("action", html)
    # The mirrored navbar carries odoo.com's sign-out link; hitting it logs
    # the local visitor out of the mirror. Intentional sign-out stays
    # available in the backend/portal user menu.
    html = re.sub(
        r'href="[^"]*web/session/logout[^"]*"',
        r'href="#" data-disabled="signout"',
        html,
    )
    html = _inject_livechat_shim(html, base)

    html = html.replace(f"{base}{_ODOO_ORIGIN}", _ODOO_ORIGIN)
    html = re.sub(rf"{re.escape(base)}+", base, html)
    html = _rewrite_extra_media(html, base)
    # odoo.com adds this accessible hint to every target=_blank dropdown item.
    html = re.sub(
        r'(<a[^>]*class="[^"]*dropdown-item[^"]*"[^>]*target="_blank"[^>]*>)'
        r'(.*?)(</a>)',
        lambda m: (m.group(0) if "visually-hidden" in m.group(2)
                   else m.group(1) + m.group(2)
                   + '<span class="visually-hidden"> (Open in new tab)</span>'
                   + m.group(3)),
        html,
        flags=re.S,
    )
    html = _align_header_buttons(html)

    return html.encode("utf-8")


def personalize_account_home(
    body: bytes,
    *,
    name: str,
    email: str,
    street: str,
    phone: str,
    avatar_url: str,
) -> bytes:
    """Show the signed-in user on /my. The saved page belongs to one odoo.com account."""
    from html import escape

    text = body.decode("utf-8", errors="replace")
    safe_name = escape(name or "")
    safe_email = escape(email or "")
    safe_street = escape(street or "")
    safe_phone = escape(phone or "")
    text = re.sub(
        r'(<h5 class="mb-0">)[^<]*(</h5>)',
        rf"\1{safe_name}\2",
        text,
    )
    text = re.sub(r'(itemprop="email">)[^<]*', rf"\1{safe_email}", text)
    text = re.sub(r'(itemprop="streetAddress">)[^<]*', rf"\1{safe_street}", text)
    text = re.sub(
        r'(<div itemprop="telephone">)[^<]*(</div>)',
        rf"\1{safe_phone}\2",
        text,
    )
    text = re.sub(
        r'(<img class="(?:o_avatar rounded|rounded object-fit-cover)" alt="Contact"(?: width="50")? src=")[^"]+',
        rf"\1{avatar_url}",
        text,
    )
    return text.encode("utf-8")


_SIGNIN_LI = re.compile(
    rb'<li class="nav-item o_no_autohide_item">\s*'
    rb'<a href="[^"]*/web/login"[^>]*>\s*Sign in\s*</a>\s*</li>',
    re.I,
)


def show_local_user(body, name: str = "", avatar_url: str = ""):
    """Replace odoo.com's signed-out "Sign in" item with its exact signed-in
    user menu: user-circle icon + My Account / My Databases / Logout."""
    was_bytes = isinstance(body, bytes)
    text = body.decode("utf-8", errors="replace") if was_bytes else body
    raw = text.encode("utf-8")
    if not _SIGNIN_LI.search(raw):
        return body
    replacement = (
        '<li class="nav-item dropdown mx-lg-1 o_no_autohide_item">'
        '<a href="#" role="button" data-bs-toggle="dropdown" class="dropdown-toggle nav-link">'
        '<div class="d-inline-block"><i class="fa fa-1x fa-fw fa-user-circle-o"></i></div></a>'
        '<div role="menu" class="dropdown-menu js_usermenu dropdown-menu-end">'
        '<a href="/my/home" role="menuitem" class="dropdown-item ps-3">'
        '<i class="fa fa-fw fa-id-card-o me-1 small text-primary-emphasis"></i> My Account</a>'
        '<a href="/my/databases" role="menuitem" class="dropdown-item ps-3">'
        '<i class="fa fa-fw fa-database me-1 small text-muted"></i> My Databases</a>'
        '<div id="o_logout_divider" class="dropdown-divider"></div>'
        '<form method="POST" action="/web/session/logout?redirect=/" role="menuitem" class="dropdown-item p-0">'
        '<input type="hidden" name="csrf_token" value="0"/>'
        '<button id="o_logout" type="submit" class="btn w-100 ps-3 text-start">'
        '<i class="fa fa-fw fa-sign-out small text-primary-emphasis"></i> Logout</button>'
        '</form></div></li>'
    ).encode("utf-8")
    updated = _SIGNIN_LI.sub(replacement, raw, count=1)
    return updated if was_bytes else updated.decode("utf-8")


def inject_local_csrf(body: bytes, token: str) -> bytes:
    """Replace odoo.com's cached CSRF token with this visitor's session token.

    The logout form is stored in the shared page cache, so its token belongs to
    whoever fetched the page, not the person clicking Log out.
    """
    if not token or b"csrf_token" not in body:
        return body
    text = body.decode("utf-8", errors="replace")

    def repl_input(match: re.Match) -> str:
        tag = match.group(0)
        if not re.search(r"""name=["']csrf_token["']""", tag):
            return tag
        if re.search(r"""value=["']""", tag):
            return re.sub(
                r"""(value=["'])[^"']*(["'])""",
                rf"\g<1>{token}\2",
                tag,
                count=1,
            )
        return tag

    text = re.sub(r"<input\b[^>]*>", repl_input, text, flags=re.IGNORECASE)
    text = re.sub(r'(csrf_token\s*:\s*")[^"]*(")', rf"\g<1>{token}\2", text)
    return text.encode("utf-8")


_SIGNED_OUT_MENU = (
    '<li class="nav-item o_no_autohide_item">'
    '<a href="/web/login" class="nav-link">Sign in</a>'
    "</li>"
)


def reflect_local_login(body: bytes, logged_in: bool) -> bytes:
    """Show Sign in when this visitor is signed out.

    Mirrored pages are saved from one odoo.com login, so the header keeps a
    Logout button for everyone. After a local logout the same button is still
    on the page, and it looks like nothing happened.
    """
    if logged_in or b"o_logout" not in body:
        return body
    text = body.decode("utf-8", errors="replace")
    start = 0
    while True:
        button = text.find('id="o_logout"', start)
        if button < 0:
            button = text.find("id='o_logout'", start)
        if button < 0:
            break
        li = text.rfind("<li", 0, button)
        end = text.find("</li>", button)
        if li < 0 or end < 0:
            break
        text = text[:li] + _SIGNED_OUT_MENU + text[end + len("</li>") :]
        start = li + len(_SIGNED_OUT_MENU)
    text = text.replace('"is_public": false', '"is_public": true', 1)
    return text.encode("utf-8")


_LOGIN_BUTTON_GUARD = """<script>
(function () {
  function enable() {
    var form = document.querySelector("form.oe_login_form");
    if (!form) return;
    form.classList.remove("d-none", "o_odoo_enterprise_sign");
    form.removeAttribute("data-captcha");
    var btn = form.querySelector('button[type="submit"]');
    if (!btn) return;
    btn.disabled = false;
    btn.removeAttribute("disabled");
    btn.classList.remove("disabled", "o_btn_loading");
  }
  enable();
  document.addEventListener("DOMContentLoaded", enable);
  window.addEventListener("load", enable);
  setTimeout(enable, 50);
  setTimeout(enable, 500);
})();
</script>
"""


def prepare_login_page(body: bytes, redirect: str = "") -> bytes:
    """Keep the odoo.com login layout and let Sign in post to this server.

    The saved page hides the form. odoo.com's script then disables Sign in
    unless that email already exists on odoo.com.
    """
    text = body.decode("utf-8", errors="replace")
    text = text.replace(
        'class="oe_login_form d-none o_odoo_enterprise_sign"',
        'class="oe_login_form"',
        1,
    )
    text = text.replace(' data-captcha="login"', "", 1)
    text = text.replace('<owl-component name="web.user_switch"></owl-component>', "", 1)
    text = text.replace('"quick_login": true', '"quick_login": false', 1)
    text = text.replace('"is_public": false', '"is_public": true', 1)
    if redirect.startswith("/") and not redirect.startswith("//"):
        safe = redirect.replace('"', "")
        text = text.replace(
            '<input type="hidden" name="redirect"/>',
            f'<input type="hidden" name="redirect" value="{safe}"/>',
            1,
        )
    text = text.replace("</body>", _LOGIN_BUTTON_GUARD + "</body>", 1)
    return text.encode("utf-8")


def retouch_cached_pages(base_url: str = "http://127.0.0.1:8069") -> int:
    """Apply image URL fixes to pages already stored in the mirror cache."""
    if not _CACHE_ROOT.is_dir():
        return 0
    changed = 0
    for path in _CACHE_ROOT.iterdir():
        if not path.is_file():
            continue
        try:
            html = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        updated = _rewrite_extra_media(_upgrade_cdn_protocol(html), base_url)
        if updated != html:
            path.write_text(updated, encoding="utf-8")
            changed += 1
    return changed


def _is_login_document(body: bytes) -> bool:
    head = body[:12000].lower()
    return b"oe_login_form" in head or b"<title>login" in head


def get_mirror_page(path: str, query: str, base_url: str, force_refresh: bool = False) -> tuple[bytes, str]:
    # Appointment info pages differ only by the picked time. Use one cached
    # copy for all times; the controller injects the chosen datetime.
    if path.startswith("/appointment/") and "/info" in path:
        query = ""
    # A captured, exact copy of this odoo.com page wins over any rewriting or
    # live fetch, so the local page is byte-for-byte the real site (with all
    # assets pointing at the local CDN proxy).
    # Captured pages are saved by path alone; always look up the empty-query
    # key too, so links like /my/invoices?filterby=invoices show the real page.
    exact = _PAGES_ROOT / _cache_key(path, "")
    if exact.is_file() and not force_refresh:
        return exact.read_bytes(), "text/html; charset=utf-8"
    _CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    cache_html = _cache_file(path, query)
    if cache_html.is_file() and not force_refresh:
        cached = cache_html.read_bytes()
        if path != "/web/login" and _is_login_document(cached):
            cache_html.unlink(missing_ok=True)
        else:
            if path in ("/my", "/my/home"):
                updated = _prepare_account_home(cached.decode("utf-8", errors="replace")).encode("utf-8")
                if updated != cached:
                    cache_html.write_bytes(updated)
                return updated, "text/html; charset=utf-8"
            return cached, "text/html; charset=utf-8"

    body, ctype = fetch_upstream(path, query)
    if "text/html" in ctype:
        body = rewrite_html(body, base_url)
        if path != "/web/login" and _is_login_document(body):
            raise RuntimeError(f"{path} came back as the login page")
        if path in ("/my", "/my/home"):
            text = body.decode("utf-8", errors="replace")
            body = _prepare_account_home(text).encode("utf-8")
        cache_html.write_bytes(body)
    return body, ctype


def warm_cache(paths: list[str], base_url: str = "http://127.0.0.1:8069") -> None:
    for path in paths:
        try:
            get_mirror_page(path, "", base_url, force_refresh=True)
            _logger.info("Mirrored %s", path)
        except Exception as exc:
            _logger.warning("Could not mirror %s: %s", path, exc)


def proxy_jsonrpc(path: str, payload: bytes, timeout: float = 8.0) -> bytes:
    body, _ctype, _status = proxy_http("POST", path, "", payload, "application/json", timeout)
    return body


def proxy_http(
    method: str,
    path: str,
    query: str = "",
    payload: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 20.0,
) -> tuple[bytes, str, int]:
    """Forward one browser call to www.odoo.com and return body, type, status."""
    path = path if path.startswith("/") else f"/{path}"
    url = _ODOO_ORIGIN + path
    if query:
        url = f"{url}?{query}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "Cookie": _read_cookie_header(),
    }
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "application/octet-stream")
            return resp.read(), ctype, resp.status
    except urllib.error.HTTPError as exc:
        ctype = exc.headers.get("Content-Type", "text/plain") if exc.headers else "text/plain"
        raw = exc.read() if exc.fp else b""
        return raw, ctype, exc.code

def render_demo_ready(demo_url: str) -> bytes:
    """odoo.com-style 'your instance is ready' page pointing at the local demo."""
    safe = (
        demo_url.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Your Odoo Demo is Ready</title>
<meta http-equiv="refresh" content="3;url={safe}"/>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
         background:linear-gradient(135deg,#714B67 0%,#5d3a52 100%); color:#fff; }}
  .card {{ text-align:center; max-width:560px; padding:48px 32px; }}
  .spinner {{ width:42px; height:42px; margin:0 auto 24px; border:4px solid rgba(255,255,255,.3);
             border-top-color:#fff; border-radius:50%; animation:spin 1s linear infinite; }}
  @keyframes spin {{ to {{ transform:rotate(360deg); }} }}
  h1 {{ font-size:28px; margin:0 0 12px; }}
  p {{ opacity:.85; line-height:1.5; }}
  a.btn {{ display:inline-block; margin-top:20px; padding:12px 32px; background:#fff; color:#714B67;
          border-radius:6px; text-decoration:none; font-weight:600; }}
  .cred {{ margin-top:24px; font-size:14px; opacity:.75; }}
</style>
</head>
<body>
<div class="card">
  <div class="spinner"></div>
  <h1>Your Odoo demo is ready!</h1>
  <p>We prepared your demo instance with sample data.<br/>You are being redirected&hellip;</p>
  <a class="btn" href="{safe}">Launch your demo</a>
  <p class="cred">Login: <strong>admin</strong> &nbsp;&bull;&nbsp; Password: <strong>admin</strong></p>
</div>
<script>setTimeout(function(){{ window.location.href = "{safe}"; }}, 2000);</script>
</body>
</html>""".encode()



_TRIAL_EMPTY_FIELDS = ("username", "company_name", "db_name", "email")

# Classes the mirror removes from the trial page: `subscription-widget` keeps
# odoo.com's own widget bundle (which cannot reach odoo.com's RPCs from here)
# from binding, and `o_animate` elements stay visibility:hidden without
# odoo.com's scroll observers. `o_animate_in_children` is kept: the local
# widget script below toggles its `o_visible` exactly like the real one.
_TRIAL_STRIP_CLASSES = ("subscription-widget", "o_animate")


def localize_trial_page(html: str) -> str:
    """Prepare odoo.com's real trial page to run against the local mirror.

    The page's own widget bundle expects odoo.com's SaaS backend, so a local
    script (below) replicates its exact behaviour: the two steps, the apps
    side panel, the domain availability check against the local demo data
    and the submit validation with odoo.com's messages. The RPCs it calls
    are answered by OdooComTrial. reCAPTCHA is dropped (its site key only
    works on odoo.com) and snapshot field values are cleared.
    """
    if "o_trial_step_1" not in html:
        return html

    def fix_tag(match: re.Match) -> str:
        tag = match.group(0)
        cls_m = re.search(r'class="([^"]*)"', tag)
        if not cls_m:
            return tag
        tokens = cls_m.group(1).split()
        new_tokens = [t for t in tokens if t not in _TRIAL_STRIP_CLASSES]
        if new_tokens == tokens:
            return tag
        return tag.replace(cls_m.group(0), 'class="{}"'.format(" ".join(new_tokens)), 1)

    html = re.sub(r"<(?:section|div|form|main)\b[^>]*>", fix_tag, html, flags=re.IGNORECASE)

    def clear_field(match: re.Match) -> str:
        tag = match.group(0)
        name_m = re.search(r'name="([^"]*)"', tag)
        if not name_m or name_m.group(1) not in _TRIAL_EMPTY_FIELDS:
            return tag
        return re.sub(r'(value=")[^"]*(")', r"\g<1>\g<2>", tag)

    html = re.sub(r"<input\b[^>]*>", clear_field, html, flags=re.IGNORECASE)
    html = re.sub(r"<script\b[^>]*recaptcha[^>]*>\s*</script>", "", html, flags=re.IGNORECASE)
    html = html.replace("</main>", _TRIAL_WIDGET_SCRIPT + "</main>", 1)
    return html


_TRIAL_WIDGET_SCRIPT = """
<style>
/* odoo.com shows 3 app cards per row from the xl breakpoint up. Stretch
   the lg range (992-1199px effective width, e.g. 1280px screens at 125%
   scaling) to the same 3-per-row layout instead of 2. */
@media (min-width: 992px) and (max-width: 1199.98px) {
    .choose-app-list [class*="col-lg-6"] { width: 33.3333333333%; }
}
</style>
<script>
// Local replica of odoo.com's SubscriptionWidget (start_trial.js). Same
// steps, side panel, domain availability UX and validation messages; the
// RPCs go to the local mirror which checks domains against local data.
(function () {
    "use strict";
    var DB_NAME_REGEX = /^([a-z0-9][a-z0-9-]{2,}[a-z0-9])$/;
    var DB_NAME_MIN_LENGTH = 4;
    var DB_NAME_MAX_LENGTH = 50;
    var MAX_STARTING_APPS = 10;
    var ONE_APP_FREE_EXCLUDE = ["delivery_dhl", "delivery_ups", "delivery_usps", "delivery_fedex",
        "delivery_temando", "sale_ebay", "crm_voip", "voip", "delivery_bpost",
        "delivery_easypost", "sale_amazon"];

    var boxes = Array.prototype.slice.call(document.querySelectorAll(".openerp_enterprise_trial_app_checkbox"));
    var form = document.querySelector(".oe_start_trial_form");
    if (!boxes.length || !form) { return; }
    var companyEl = document.getElementById("company-name");
    var dbInput = document.getElementById("db-name");
    var dbReadOnlyWrap = document.querySelector(".field-db-name-read-only");
    var dbReadOnly = document.getElementById("db-name-read-only");
    var dbSuffix = document.getElementById("db-name-suffix");
    var dbSection = document.querySelector(".db-name-section");
    var warnIcons = document.querySelectorAll(".field-db-name-read-only .fa-exclamation-triangle, .db-name-section .fa-exclamation-triangle");
    var header = document.querySelector(".o_trial_step2_header");
    var panel = document.querySelector(".choose-app-info-panel");
    var appListEl = document.querySelector(".choose-app-list");
    var selectedAppInput = document.getElementById("selected-app");

    var state = { step: 1, customDomain: false, wanted: "", available: "",
        slugified: "", lastChecked: "", lastAvailable: "", checkTimer: null };

    function slugify(value) {
        return value.trim().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "")
            .replace(/[^\\w\\s-]/g, "").replace(/[\\s-_]+/g, "-").toLowerCase();
    }
    function checkDbNameValidity(name) {
        return !/\\s/.test(name) && name.length >= DB_NAME_MIN_LENGTH &&
            name.length <= DB_NAME_MAX_LENGTH && DB_NAME_REGEX.test(name);
    }
    function rpcCall(url, params) {
        return fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", params: params, id: Date.now() }),
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (d.error) { throw new Error("rpc"); }
            return d.result;
        });
    }
    function slideDown(el) {
        el.style.display = "block";
    }
    function slideUp(el) {
        el.style.display = "none";
    }

    function checkedBoxes() {
        return boxes.filter(function (cb) { return cb.checked; });
    }
    function getDepends(cb) {
        return (cb.dataset.appDepends || "").split(",").filter(function (n) { return n !== ""; });
    }
    function oneAppFreeModuleList() {
        var checked = checkedBoxes();
        if (!checked.length) { return false; }
        var deps = [];
        checked.forEach(function (app) { deps = deps.concat(getDepends(app)); });
        deps = deps.filter(function (item, pos) { return deps.indexOf(item) === pos; });
        var matchAll = [];
        checked.forEach(function (app) {
            var appDeps = getDepends(app);
            if (deps.every(function (r) { return appDeps.indexOf(r) !== -1; })) {
                matchAll.push(app.dataset.appName);
            }
        });
        if (matchAll.length >= 1 && !ONE_APP_FREE_EXCLUDE.some(function (r) {
            return checked.map(function (o) { return o.dataset.app; }).indexOf(r) !== -1;
        })) { return matchAll; }
        return false;
    }
    function isWebsiteCategory() {
        var cats = [];
        checkedBoxes().forEach(function (cb) {
            if (cats.indexOf(cb.dataset.appcateg) === -1) { cats.push(cb.dataset.appcateg); }
        });
        return cats.length === 1 && cats[0] === "website";
    }
    function displayInfoPanelFree() {
        var withName = checkedBoxes().filter(function (cb) { return cb.dataset.appName; });
        return !withName.length || !!oneAppFreeModuleList();
    }

    function updateSidePanel() {
        var checked = checkedBoxes();
        var msgEl = document.querySelector(".openerp_enterprise_multi_trial_message");
        if (msgEl) {
            if (displayInfoPanelFree()) {
                msgEl.innerHTML = "<b>Free</b>, with <b>unlimited</b> users, <b>forever</b>.";
                msgEl.classList.remove("alert-info");
                msgEl.classList.add("alert-success");
            } else {
                msgEl.innerHTML = checked.length >= MAX_STARTING_APPS
                    ? "<b>15 days free trial</b>.<br class=\\"d-none d-lg-block\\"> No credit card required.<br>You can select at most <b>10 apps</b> to start with. You can install more apps later."
                    : "<b>15 days free trial</b>.<br class=\\"d-none d-lg-block\\"> No credit card required.";
                msgEl.classList.add("alert-info");
                msgEl.classList.remove("alert-success");
            }
        }
        var count = document.querySelector(".choose-app-info-panel h5 b");
        if (count) { count.textContent = checked.length; }
        var label = document.querySelector("span.choose-app-info-panel-app-label");
        if (label) { label.textContent = checked.length > 1 ? "Apps" : "App"; }
        var list = document.querySelector(".choose-app-info-panel ul");
        if (list) {
            list.innerHTML = checked.map(function (cb) {
                return '<li class="d-inline-flex d-lg-flex align-items-center w-50 w-lg-auto fw-bold small mb-1">' +
                    '<img height="32px" class="rounded-1 shadow-sm bg-white p-2 me-2" src="' + (cb.dataset.icon || "") + '"/>' +
                    (cb.dataset.title || cb.dataset.app) + "</li>";
            }).join("");
        }
        if (panel) {
            var hide = checked.length < 1;
            panel.classList.toggle("opacity-100", hide);
            panel.classList.toggle("d-none", hide);
        }
        if (appListEl) {
            var none = checked.length < 1;
            appListEl.classList.toggle("offset-lg-1", none);
            appListEl.classList.toggle("col-lg-10", none);
            appListEl.classList.toggle("col-lg-8", !none);
            appListEl.classList.toggle("col-xl-9", !none);
        }
        var websiteOnly = isWebsiteCategory();
        var sizeRow = document.querySelector("div.row:has(> div > div.field-company-size)");
        if (sizeRow) { sizeRow.classList.toggle("d-none", websiteOnly); }
        var companyLabel = document.querySelector("div.field-company label");
        if (companyLabel) { companyLabel.textContent = websiteOnly ? "Website Name" : "Company Name"; }
        if (websiteOnly) {
            var sizeSel = form.querySelector("select[name='company_size']");
            if (sizeSel) { sizeSel.value = "1-5"; }
            var planSel = form.querySelector("select[name='plan']");
            if (planSel && !planSel.value) { planSel.value = "plan_to_use"; }
        }
    }

    function selectApp() {
        var checked = checkedBoxes();
        if (checked.length >= MAX_STARTING_APPS) {
            boxes.forEach(function (cb) {
                if (!cb.checked) { cb.disabled = true; cb.parentNode.classList.add("disabled"); }
            });
        } else {
            boxes.forEach(function (cb) { cb.disabled = false; cb.parentNode.classList.remove("disabled"); });
        }
        var selectedApp = selectedAppInput.value;
        if (checked.length > 0 && selectedApp !== "template") {
            selectedAppInput.value = checked.map(function (cb) { return cb.dataset.app; }).join(":");
        }
        updateSidePanel();
    }

    function updateHeader() {
        if (!header) { return; }
        var checked = checkedBoxes();
        var brandData = {};
        try {
            var appsSpan = document.querySelector("span[data-brand-apps]");
            var indSpan = document.querySelector("span[data-brand-industries]");
            brandData = Object.assign({},
                appsSpan ? JSON.parse(appsSpan.dataset.brandApps) : {},
                indSpan ? JSON.parse(indSpan.dataset.brandIndustries) : {});
        } catch (e) {}
        var selectedApp = selectedAppInput.value;
        if (checked.length > 1) {
            header.innerHTML = '<h6 class="mb-0">' + checked.length + " apps selected</h6>";
        } else if (checked.length === 1 && selectedApp && selectedApp !== "template" && brandData[selectedApp]) {
            var d = brandData[selectedApp];
            header.innerHTML = '<img src="' + d.src_png + '" width="40px" class="me-2 bg-white p-2 shadow-sm rounded-1" alt="Odoo icon"/>' +
                '<h6 class="mb-0">' + d.title + "</h6>";
        } else if (selectedApp && selectedApp !== "template") {
            header.innerHTML = '<h6 class="mb-0"></h6>';
            header.querySelector("h6").textContent = selectedApp;
        } else {
            header.innerHTML = '<h6 class="mb-0">No app selected</h6>';
        }
    }

    function updatePageContent() {
        [1, 2].forEach(function (step) {
            document.querySelectorAll(".o_trial_step_" + step).forEach(function (block) {
                block.classList.toggle("d-none", state.step !== step);
                setTimeout(function () {
                    block.querySelectorAll(".o_animate_in_children").forEach(function (el) {
                        el.classList.toggle("o_visible", state.step === step);
                    });
                }, 10);
            });
        });
        updateHeader();
        window.scrollTo({ top: 0, behavior: "smooth" });
    }

    function refreshWarning() {
        var show = state.available !== state.wanted && checkDbNameValidity(state.available);
        warnIcons.forEach(function (icon) { icon.classList.toggle("d-none", !show); });
        if (dbSuffix) {
            if (!state.available || state.available === state.wanted) {
                dbSuffix.textContent = "";
            } else {
                var p = 0;
                var minLen = Math.min(state.wanted.length, state.available.length);
                while (p < minLen && state.wanted[p] === state.available[p]) { p++; }
                dbSuffix.textContent = state.available.slice(p);
            }
        }
    }

    function checkDbName(wanted) {
        if (!checkDbNameValidity(wanted)) { return; }
        if (wanted === state.lastChecked && state.lastAvailable) {
            state.available = state.lastAvailable;
            refreshWarning();
            return;
        }
        rpcCall("/odoo-enterprise/trial-check-dbname", { db_name: wanted }).then(function (res) {
            if (wanted !== state.wanted) { state.available = ""; refreshWarning(); return; }
            state.available = res || "";
            if (res) { state.lastChecked = wanted; state.lastAvailable = res; }
            refreshWarning();
        }).catch(function () {});
    }
    function debouncedCheck() {
        clearTimeout(state.checkTimer);
        state.checkTimer = setTimeout(function () { checkDbName(state.wanted); }, 1000);
    }

    function changeCompanyName() {
        if (state.customDomain) { return; }
        var slug = slugify(companyEl.value);
        if (slug === state.slugified) { return; }
        state.slugified = slug;
        state.wanted = slug;
        state.available = "";
        if (slug.length > 0) {
            dbReadOnly.textContent = slug;
            if (window.getComputedStyle(dbReadOnlyWrap).display === "none") { slideDown(dbReadOnlyWrap); }
            if (checkDbNameValidity(slug)) { debouncedCheck(); }
        } else {
            slideUp(dbReadOnlyWrap);
        }
        dbInput.value = slug;
        refreshWarning();
    }

    function changeDbName() {
        var val = dbInput.value;
        if (val === state.wanted) { return; }
        state.wanted = val;
        state.available = "";
        refreshWarning();
        if (checkDbNameValidity(val)) { debouncedCheck(); }
    }

    function editDbName(ev) {
        ev.preventDefault();
        state.customDomain = true;
        state.wanted = state.available;
        dbInput.value = state.available;
        dbReadOnlyWrap.classList.add("d-none");
        dbSection.classList.remove("d-none");
    }

    function showOverlay() {
        var st = document.createElement("style");
        st.textContent = "@keyframes trialspin{to{transform:rotate(360deg)}}";
        document.head.appendChild(st);
        var ov = document.createElement("div");
        ov.id = "oe_trial_overlay";
        ov.style.cssText = "position:fixed;inset:0;background:#fff;z-index:10000;" +
            "display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px";
        ov.innerHTML = '<div style="font-size:40px;font-weight:700;color:#714B67;' +
            'letter-spacing:-2px;font-family:inherit;line-height:1">odoo</div>' +
            '<div style="width:48px;height:48px;border:5px solid #e9e3ec;' +
            'border-top-color:#714B67;border-radius:50%;animation:trialspin 1s linear infinite"></div>' +
            '<h4 style="color:#714B67;font-weight:600;margin:0">Creating your database&hellip;</h4>' +
            '<p style="color:#6c757d;margin:0">This will only take a few seconds.</p>';
        document.body.appendChild(ov);
    }
    function hideOverlay() {
        var ov = document.getElementById("oe_trial_overlay");
        if (ov) { ov.remove(); }
    }

    function onSubmit(ev) {
        ev.preventDefault();
        document.querySelectorAll(".error_message_note").forEach(function (e) { e.remove(); });
        var inputDbName = dbInput.value;
        if (!state.customDomain && state.available) {
            inputDbName = state.available;
            dbInput.value = state.available;
        }
        var errors = [];
        function buildError(message) {
            var container = document.createElement("div");
            container.setAttribute("class", "alert alert-danger error_message_note small rounded-1 py-2 mt-n2 mb-4");
            container.append(document.createTextNode(message));
            return container;
        }
        var emailInput = form.querySelector("input[name='email']");
        var sizeInput = form.querySelector("input[name='company_size'],select[name='company_size']");
        var planInput = form.querySelector("input[name='plan'],select[name='plan']");
        var phoneInput = form.querySelector("#phone");
        if (!(emailInput.value && emailInput.value.trim().match(/^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,63}$/))) {
            errors.push({ message: buildError("Please double-check your email"), element: form.querySelector(".field-email") });
        }
        if (!inputDbName) {
            errors.push({ message: buildError("Please choose your domain name"), element: dbSection });
        } else if (/\\s/.test(inputDbName)) {
            errors.push({ message: buildError("Spaces are not allowed in domain names"), element: dbSection });
        } else if (inputDbName.length < DB_NAME_MIN_LENGTH) {
            errors.push({ message: buildError("Your domain must be at least 4 characters long"), element: dbSection });
        } else if (inputDbName.length > DB_NAME_MAX_LENGTH) {
            errors.push({ message: buildError("Your domain must be less than 50 characters long"), element: dbSection });
        } else if (!DB_NAME_REGEX.test(inputDbName)) {
            errors.push({ message: buildError("Special characters are not allowed in domain names"), element: dbSection });
        } else if (state.available !== inputDbName) {
            errors.push({ message: buildError("Unavailable domain name. Please choose another one."), element: dbSection });
        }
        if (!sizeInput.value) {
            errors.push({ message: buildError("Please indicate your company's size"), element: sizeInput });
        }
        if (!planInput.value) {
            errors.push({ message: buildError("Please let us know your primary interest"), element: planInput });
        }
        if (phoneInput.value.length <= 8) {
            errors.push({ message: buildError("A valid phone number is required"), element: form.querySelector(".field-phone") });
        }
        if (errors.length > 0) {
            errors.forEach(function (error) { if (error.element) { error.element.after(error.message); } });
            return;
        }
        var freeList = oneAppFreeModuleList();
        if (freeList && selectedAppInput.value.indexOf(":")) {
            selectedAppInput.value = freeList;
        }
        showOverlay();
        var data = {};
        new FormData(form).forEach(function (v, k) { data[k] = v; });
        data.selected_app = selectedAppInput.value;
        rpcCall("/odoo-enterprise/submit-trial", data).then(function (res) {
            if (res && res.redirect) {
                var parsed = new URL(res.redirect, window.location.origin);
                var redirectParams = {};
                parsed.searchParams.forEach(function (v, k) { redirectParams[k] = v; });
                redirectParams.csrf_token = (window.odoo && odoo.csrf_token) || "";
                var postForm = document.createElement("form");
                postForm.method = "POST";
                postForm.action = parsed.origin + parsed.pathname;
                postForm.style.display = "none";
                Object.keys(redirectParams).forEach(function (k) {
                    var inp = document.createElement("input");
                    inp.type = "hidden";
                    inp.name = k;
                    inp.value = redirectParams[k];
                    postForm.appendChild(inp);
                });
                document.body.appendChild(postForm);
                postForm.submit();
            } else {
                hideOverlay();
            }
        }).catch(function () { hideOverlay(); });
    }

    boxes.forEach(function (cb) { cb.addEventListener("change", selectApp); });
    document.querySelectorAll(".openerp_enterprise_validate_trial").forEach(function (btn) {
        btn.addEventListener("click", function (ev) {
            ev.preventDefault();
            state.step += 1;
            updatePageContent();
        });
    });
    document.querySelectorAll(".back-to-choose-app-step").forEach(function (a) {
        a.addEventListener("click", function (ev) {
            ev.preventDefault();
            state.step -= 1;
            updatePageContent();
        });
    });
    var editBtn = document.getElementById("edit-db-name");
    if (editBtn) { editBtn.addEventListener("click", editDbName); }
    if (companyEl) {
        companyEl.addEventListener("keyup", changeCompanyName);
        companyEl.addEventListener("change", changeCompanyName);
    }
    if (dbInput) {
        dbInput.addEventListener("keyup", changeDbName);
        dbInput.addEventListener("change", changeDbName);
    }
    form.addEventListener("submit", onSubmit);

    updateSidePanel();
    updatePageContent();
})();
</script>
"""

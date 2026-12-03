"""Prompt-specific website generation for AI Builder trials.

Every business gets its own copy, sections and images. Nothing here is a
fixed template: all text and all image prompts come from OpenAI, and the
images themselves come from OpenAI's image API.
"""

import base64
import html
import io
import logging

_logger = logging.getLogger(__name__)

SITE_SYSTEM = (
    "You design the public homepage of a real business. Reply with ONLY a "
    "JSON object, no prose:\n"
    "{\n"
    '  "business_type": "short label for this kind of business",\n'
    '  "hero_title": "attention-grabbing headline, max 7 words",\n'
    '  "hero_subtitle": "one or two sentences, max 25 words",\n'
    '  "about_title": "heading for the about section",\n'
    '  "about_text": "two or three sentences about what this business does",\n'
    '  "sections": [{"title": "...", "text": "..."}, ... 3 sections that '
    "matter for this exact business],\n"
    '  "category": "one short shop/service category name",\n'
    '  "products": [{"name": "...", "price": 0.0, "description": "one line", '
    '"image_prompt": "short visual description"}, ... 6 real products, '
    "menu items, services or membership plans this business offers],\n"
    '  "hero_image_prompt": "short description of a wide hero photo for this '
    'business",\n'
    '  "about_image_prompt": "short description of a supporting photo",\n'
    '  "primary_color": "#hex",\n'
    '  "accent_color": "#hex"\n'
    "}\n"
    "Write specific, believable copy for the given business only. If the "
    "description states an exact headline, slogan or page title, use it "
    "verbatim. Never use "
    "placeholder text, generic marketing filler, or the words 'Enhance your "
    "experience', 'Key Metrics', 'Useful options', 'More leads' or 'Amazing "
    "pages'. Prices must be realistic numbers. Create nothing extra: no "
    "invented services, features or sections that the business did not ask "
    "for; every section and product must come from the description."
)


PAGES_SYSTEM = (
    "You write the inner pages of a real business website. Reply with ONLY "
    "a JSON object, no prose:\n"
    '{"pages": [\n'
    '  {"slug": "/about", "title": "About Us", "intro": "one sentence",\n'
    '   "sections": [{"title": "...", "text": "..."}, ... exactly 3 sections],\n'
    '   "bullets": ["short item", ... exactly 4],\n'
    '   "image_prompt": "short description of one relevant photo"}\n'
    "]}\n"
    "Write copy for EXACTLY the pages listed in the request, never more. The "
    "text must be specific and believable for this business only; no "
    "placeholder text and no generic marketing filler. Keep intros under 30 "
    "words and each section under 60 words."
)

PAGE_LIST_SYSTEM = (
    "List the website pages a client asked for. Reply with ONLY a JSON object: "
    '{"pages": [{"title": "Home", "slug": "/"}, ...]}. '
    "Use only pages explicitly requested in the text. If the text does not "
    "name any page, return Home plus at most 4 core pages that the business "
    "clearly needs (for example About, Services or Products, Contact). "
    "Never invent extras; never add a shop or blog unless asked. Maximum 8."
)

EDIT_SYSTEM = (
    "You edit a finished static website. Reply with ONLY a JSON object:\n"
    '{\n'
    '  "message": "one sentence saying what you changed",\n'
    '  "brand": "unchanged site brand",\n'
    '  "spec": { ...the COMPLETE updated homepage spec (same keys as the '
    'provided one)... },\n'
    '  "pages": [{"title": "...", "slug": "/..."}, ... ALL final pages, '
    'Home first, maximum 8],\n'
    '  "contents": {"/slug": {"title": "...", "intro": "...", '
    '"sections": [{"title": "...", "text": "..."}], '
    '"bullets": ["..."], "image_prompt": "..."}, ... for every non-home page},\n'
    '  "products": [ ...the COMPLETE updated products/services list... ]\n'
    "}\n"
    "Return the COMPLETE final site, not a diff: repeat every unchanged "
    "page and value exactly as given. Apply ONLY the requested edit: add, "
    "remove or rename a page, change copy or a headline, change colours "
    "(spec.primary_color / spec.accent_color), add or drop a service. "
    "Never add pages, sections or products the edit did not ask for. "
    "Keep Home as slug '/'."
)


def esc(value):
    return html.escape(str(value or ""), quote=True)


def store_image(env, b64_data, name):
    """Store a generated PNG as a public attachment; return its web URL."""
    if not b64_data:
        return ""
    try:
        raw = base64.b64decode(b64_data)
        # Full-size PNGs from the image API are several MB each; a site with
        # eight of them would fill the disk. Downscale to compact JPEGs.
        try:
            from PIL import Image

            img = Image.open(io.BytesIO(raw)).convert("RGB")
            img.thumbnail((900, 900))
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=82, optimize=True)
            raw = buffer.getvalue()
            suffix, mimetype = ".jpg", "image/jpeg"
        except Exception:
            suffix, mimetype = ".png", "image/png"
        attachment = env["ir.attachment"].sudo().create({
            "name": name + suffix,
            "raw": raw,
            "mimetype": mimetype,
            "public": True,
        })
        return "/web/image/%s" % attachment.id
    except Exception:
        _logger.exception("site_gen: could not store image %s", name)
        return ""


def render_homepage(spec, images, products, shop_enabled=True):
    """Build a complete homepage arch_db body for website.layout."""
    primary = str(spec.get("primary_color") or "#714B67")[:16]
    accent = str(spec.get("accent_color") or "#f5f1ee")[:16]

    hero_style = (
        "background-image:url('%s');background-size:cover;"
        "background-position:center;min-height:420px;"
        % esc(images.get("hero") or "")
    ) if images.get("hero") else (
        "background:%s;min-height:420px;" % esc(primary)
    )
    actions = '<a href="/contactus" class="btn btn-light btn-lg mr-2">Get in touch</a>'
    if products and shop_enabled:
        actions += '<a href="/shop" class="btn btn-outline-light btn-lg">Shop now</a>'
    hero = (
        '<section class="s_cover pt80 pb80" style="%s">'
        '<div class="container"><div class="row"><div class="col-lg-12 '
        'pt96 pb96 text-center text-white">'
        '<h1 class="display-3">%s</h1><p class="lead">%s</p>'
        '<p class="mt-4">%s</p>'
        '</div></div></div></section>'
        % (hero_style, esc(spec.get("hero_title")),
           esc(spec.get("hero_subtitle")), actions)
    )

    about_img = images.get("about") or ""
    about_media = (
        '<img src="%s" class="img-fluid rounded w-100" alt="%s" loading="lazy"/>'
        % (esc(about_img), esc(spec.get("about_title")))
    ) if about_img else ""
    about = (
        '<section class="pt80 pb80" style="background:%s">'
        '<div class="container"><div class="row align-items-center">'
        '<div class="col-lg-6"><h2>%s</h2><p>%s</p></div>'
        '<div class="col-lg-6">%s</div>'
        '</div></div></section>'
        % (esc(accent), esc(spec.get("about_title")),
           esc(spec.get("about_text")), about_media)
    )

    cards = []
    for section in (spec.get("sections") or [])[:4]:
        if not isinstance(section, dict):
            continue
        cards.append(
            '<div class="col-md-4 mb-4"><div class="h-100 p-4 rounded" '
            'style="background:%s;border:1px solid rgba(0,0,0,.05)">'
            '<h4 style="color:%s">%s</h4><p>%s</p></div></div>'
            % (esc(accent), esc(primary), esc(section.get("title")),
               esc(section.get("text")))
        )
    sections_html = (
        '<section class="pt80 pb64"><div class="container">'
        '<div class="row">%s</div></div></section>' % "".join(cards)
    ) if cards else ""

    items = []
    for index, item in enumerate(products[:8]):
        if not isinstance(item, dict):
            continue
        pic = images.get("product_%s" % index) or ""
        media = (
            '<img src="%s" class="card-img-top" alt="%s" loading="lazy" '
            'style="height:220px;object-fit:cover"/>' % (esc(pic), esc(item.get("name")))
        ) if pic else ""
        price = item.get("price")
        try:
            price_text = "%.2f" % float(price)
        except (TypeError, ValueError):
            price_text = ""
        items.append(
            '<div class="col-md-4 col-lg-3 mb-4"><div class="card h-100">'
            '%s<div class="card-body"><h5 class="card-title">%s</h5>'
            '<p class="card-text small">%s</p>'
            '<p class="mb-0 font-weight-bold" style="color:%s">%s</p>'
            '</div></div></div>'
            % (media, esc(item.get("name")), esc(item.get("description")),
               esc(primary), esc(price_text))
        )
    shop = (
        '<section class="pt64 pb80" style="background:%s"><div class="container">'
        '<h2 class="mb-4">%s</h2><div class="row">%s</div>'
        '</div></section>'
        % (esc(accent), esc(spec.get("category") or "Our offering"), "".join(items))
    ) if items else ""

    cta_link = "/shop" if (products and shop_enabled) else "/contactus"
    cta_label = "Browse the shop" if (products and shop_enabled) else "Get in touch"
    cta = (
        '<section class="pt80 pb80 text-center" style="background:%s;color:#fff">'
        '<div class="container"><h2>%s</h2><p class="lead mb-4">%s</p>'
        '<a href="%s" class="btn btn-light btn-lg">%s</a>'
        '</div></section>'
        % (esc(primary), esc(spec.get("hero_title")),
           esc(spec.get("hero_subtitle")), cta_link, cta_label)
    )

    return (
        '<t t-call="website.layout" pageName.f="homepage">\n'
        '    <div id="wrap" class="oe_structure">\n'
        '        %s\n        %s\n        %s\n        %s\n        %s\n'
        '    </div>\n</t>\n'
        % (hero, about, sections_html, shop, cta)
    )


def render_page(spec, page, image_url=""):
    """Build a complete inner-page arch_db body for website.layout from an
    OpenAI-written page spec. Every page shares the site's colours/hero so
    the branding stays consistent, but content is page-specific."""
    primary = str(spec.get("primary_color") or "#714B67")[:16]
    accent = str(spec.get("accent_color") or "#f5f1ee")[:16]
    title = page.get("title") or ""
    intro = page.get("intro") or ""
    bullets = [str(b) for b in (page.get("bullets") or []) if str(b).strip()][:6]

    if image_url:
        hero_style = (
            "background-image:linear-gradient(rgba(0,0,0,.55),rgba(0,0,0,.55)),"
            "url('%s');background-size:cover;background-position:center;"
            % esc(image_url)
        )
    else:
        hero_style = "background:%s;" % esc(primary)
    hero = (
        '<section class="s_cover pt64 pb64" style="%s min-height:280px">'
        '<div class="container text-center text-white py-5">'
        '<h1 class="display-4">%s</h1><p class="lead mb-0">%s</p>'
        '</div></section>' % (hero_style, esc(title), esc(intro))
    )

    cards = []
    for section in (page.get("sections") or [])[:4]:
        if not isinstance(section, dict):
            continue
        cards.append(
            '<div class="col-md-4 mb-4"><div class="h-100 p-4 rounded" '
            'style="background:%s;border:1px solid rgba(0,0,0,.06)">'
            '<h4 style="color:%s">%s</h4><p class="mb-0">%s</p></div></div>'
            % (esc(accent), esc(primary), esc(section.get("title")),
               esc(section.get("text")))
        )
    sections_html = (
        '<section class="pt80 pb64"><div class="container"><div class="row">'
        '%s</div></div></section>' % "".join(cards)
    ) if cards else ""

    if bullets:
        lis = "".join('<li class="mb-2">%s</li>' % esc(b) for b in bullets)
        bullets_html = (
            '<section class="pt16 pb80"><div class="container">'
            '<div class="row"><div class="col-lg-8 mx-auto">'
            '<ul class="lead" style="color:%s">%s</ul>'
            '</div></div></div></section>' % (esc(primary), lis)
        )
    else:
        bullets_html = ""

    cta = (
        '<section class="pt64 pb80 text-center" style="background:%s;color:#fff">'
        '<div class="container"><h2>%s</h2>'
        '<a href="/contact" class="btn btn-light btn-lg mt-3">Get in touch</a>'
        '</div></section>'
        % (esc(primary), esc(spec.get("hero_title") or title))
    )

    return (
        '<t t-call="website.layout">\n'
        '    <div id="wrap" class="oe_structure">\n'
        '        %s\n        %s\n        %s\n        %s\n'
        '    </div>\n</t>\n'
        % (hero, sections_html, bullets_html, cta)
    )

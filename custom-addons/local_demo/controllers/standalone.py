"""Generate a pure static website (HTML + CSS + JS) from an AI Builder prompt.

Nothing here touches Odoo models, views or website.page: the output is a
folder of plain files that any static server can host. All copy and the
image prompts come from OpenAI; the caller provides already-saved images.
"""

import html
import os

_IMG_FALLBACK = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' width='1200' height='700'%3E"
    "%3Crect width='1200' height='700' fill='%23141822'/%3E"
    "%3C/svg%3E"
)


def esc(value):
    return html.escape(str(value or ""), quote=True)


def page_file(slug):
    """URL slug -> static file name."""
    slug = (slug or "/").strip()
    if slug in ("", "/"):
        return "index.html"
    return slug.strip("/").replace("/", "-") + ".html"


def _link_for(pages, *wanted, fallback="index.html"):
    """First requested page whose slug contains one of the wanted words."""
    for page in pages:
        slug = (page.get("slug") or "").lower()
        if any(word in slug for word in wanted):
            return page_file(page["slug"])
    return fallback


def _nav(pages, active, brand):
    links = []
    for page in pages:
        cls = ' class="active"' if page["slug"] == active else ""
        links.append(
            '<a href="%s"%s>%s</a>'
            % (page_file(page["slug"]), cls, esc(page["title"]))
        )
    cta = _link_for(pages, "contact", fallback="index.html#top")
    links.append('<a class="nav-cta" href="%s">Get in touch</a>' % cta)
    return (
        '<header class="site-header" id="top"><div class="container header-inner">'
        '<a class="brand" href="index.html">%s</a>'
        '<button class="nav-toggle" aria-label="Menu" aria-expanded="false">'
        '<span></span><span></span><span></span></button>'
        '<nav class="site-nav">%s</nav></div></header>'
        % (esc(brand), "".join(links))
    )


def _footer(pages, brand, spec):
    links = "".join(
        '<a href="%s">%s</a>' % (page_file(p["slug"]), esc(p["title"]))
        for p in pages
    )
    email = "hello@%s.com" % (
        "".join(c if c.isalnum() else "" for c in brand.lower())[:24] or "site"
    )
    return (
        '<footer class="site-footer"><div class="container footer-grid">'
        '<div><a class="brand" href="index.html">%s</a>'
        '<p class="muted">%s</p></div>'
        '<div><h4>Pages</h4><div class="footer-links">%s</div></div>'
        '<div><h4>Contact</h4><p class="muted">%s<br>+1 (555) 010-2030<br>'
        'Mon–Sat, 8:00–20:00</p></div>'
        '</div><div class="container footer-bottom">'
        '<span>© %s. All rights reserved.</span>'
        '<span>Built with AI.</span></div></footer>'
        % (
            esc(brand),
            esc(spec.get("hero_subtitle") or "A modern business website."),
            links,
            esc(email),
            esc(brand),
        )
    )


def _section(title, body):
    return (
        '<section class="section"><div class="container">'
        '<div class="section-head"><h2>%s</h2></div>%s</div></section>'
        % (esc(title), body)
    )


def _cards(sections):
    cards = []
    for index, section in enumerate(sections or []):
        if not isinstance(section, dict):
            continue
        cards.append(
            '<article class="card reveal" style="--delay:%sms">'
            '<span class="card-kicker">0%s</span>'
            '<h3>%s</h3><p>%s</p></article>'
            % (
                index * 70,
                index + 1,
                esc(section.get("title")),
                esc(section.get("text")),
            )
        )
    return '<div class="grid grid-3">%s</div>' % "".join(cards)


def _products(products, images, category="", limit=6):
    cards = []
    for index, item in enumerate((products or [])[:limit]):
        if not isinstance(item, dict):
            continue
        pic = images.get("product_%s" % index) or ""
        media = (
            '<img src="%s" alt="%s" loading="lazy">' % (esc(pic), esc(item.get("name")))
            if pic
            else ""
        )
        price = item.get("price")
        try:
            price_text = "$%.2f" % float(price)
        except (TypeError, ValueError):
            price_text = ""
        cards.append(
            '<article class="product reveal" style="--delay:%sms">'
            '<div class="product-media">%s</div>'
            '<div class="product-body"><h3>%s</h3><p>%s</p>%s</div>'
            '</article>'
            % (
                index * 70,
                media,
                esc(item.get("name")),
                esc(item.get("description")),
                '<span class="price">%s</span>' % esc(price_text) if price_text else "",
            )
        )
    if not cards:
        return ""
    return (
        '<section class="section section-alt" id="services"><div class="container">'
        '<div class="section-head"><h2>%s</h2>'
        '<p>%s</p></div><div class="grid grid-3">%s</div></div></section>'
        % (
            esc(category or "What we offer"),
            "Pick what fits you best.",
            "".join(cards),
        )
    )


def _gallery(images):
    pics = [url for key, url in images.items() if url and key != "hero"]
    if len(pics) < 2:
        return ""
    cells = "".join(
        '<figure class="gallery-item reveal" style="--delay:%sms">'
        '<img src="%s" alt="Gallery" loading="lazy"></figure>'
        % (i * 60, esc(url))
        for i, url in enumerate(pics[:8])
    )
    return (
        '<section class="section"><div class="container">'
        '<div class="section-head"><h2>Gallery</h2></div>'
        '<div class="gallery">%s</div></div></section>' % cells
    )


def _hero(spec, images, compact=False, contact_href="contact.html"):
    pic = images.get("hero") or ""
    style = (
        "background-image:linear-gradient(180deg,rgba(8,10,15,.55),"
        "rgba(8,10,15,.8)),url('%s')" % esc(pic)
        if pic
        else ""
    )
    buttons = (
        '<div class="hero-actions">'
        '<a class="btn btn-primary" href="%s">Get started</a>'
        '<a class="btn btn-ghost" href="index.html#services">Explore</a></div>'
        % contact_href
    )
    return (
        '<section class="hero%s" style="%s"><div class="container hero-inner">'
        '<span class="eyebrow">%s</span>'
        '<h1>%s</h1><p class="lead">%s</p>%s</div></section>'
        % (
            " hero-compact" if compact else "",
            style,
            esc(spec.get("business_type") or "Welcome"),
            esc(spec.get("hero_title")),
            esc(spec.get("hero_subtitle")),
            "" if compact else buttons,
        )
    )


def _page_hero(page, images):
    pic = images.get("hero") or ""
    style = (
        "background-image:linear-gradient(180deg,rgba(8,10,15,.65),"
        "rgba(8,10,15,.85)),url('%s')" % esc(pic)
        if pic
        else ""
    )
    return (
        '<section class="page-hero" style="%s"><div class="container">'
        '<h1>%s</h1><p class="lead">%s</p></div></section>'
        % (style, esc(page.get("title")), esc(page.get("intro")))
    )


def _bullets(bullets):
    items = [str(b) for b in (bullets or []) if str(b).strip()]
    if not items:
        return ""
    lis = "".join("<li>%s</li>" % esc(item) for item in items)
    return (
        '<section class="section"><div class="container narrow">'
        '<ul class="checklist">%s</ul></div></section>' % lis
    )


def _contact_block():
    return (
        '<section class="section"><div class="container contact-grid">'
        '<div><h2>Visit us</h2>'
        '<p class="muted">123 Main Street, Your City<br>'
        'Mon–Sat, 8:00–20:00<br>+1 (555) 010-2030</p>'
        '<div class="map-placeholder"><span>Map</span></div></div>'
        '<form class="contact-form" onsubmit="return false">'
        '<label>Name<input type="text" placeholder="Your name"></label>'
        '<label>Email<input type="email" placeholder="you@example.com"></label>'
        '<label>Message<textarea rows="5" placeholder="How can we help?"></textarea></label>'
        '<button class="btn btn-primary" type="submit">Send message</button>'
        '</form></div></section>'
    )


def _blog_block(page):
    cards = []
    for index, section in enumerate((page.get("sections") or [])[:3]):
        if not isinstance(section, dict):
            continue
        cards.append(
            '<article class="post reveal" style="--delay:%sms">'
            '<span class="post-date">Article %s</span>'
            '<h3>%s</h3><p>%s</p>'
            '<a class="text-link" href="#">Read more →</a></article>'
            % (index * 80, index + 1, esc(section.get("title")),
               esc(section.get("text")))
        )
    return '<div class="grid grid-3">%s</div>' % "".join(cards)


def _pricing_block(page):
    plans = []
    names = [("Basic", "Starter"), ("Premium", "Most popular"), ("Elite", "All access")]
    sections = [s for s in (page.get("sections") or []) if isinstance(s, dict)]
    for index in range(max(3, len(sections))):
        name, tag = names[index] if index < len(names) else ("Plan %s" % (index + 1), "")
        section = sections[index] if index < len(sections) else {}
        features = "".join(
            "<li>%s</li>" % esc(b) for b in (page.get("bullets") or [])[:4]
        )
        plans.append(
            '<article class="plan reveal%s" style="--delay:%sms">'
            '%s<h3>%s</h3><p>%s</p><ul>%s</ul>'
            '<a class="btn btn-primary" href="contact.html">Join now</a></article>'
            % (
                " plan-featured" if index == 1 else "",
                index * 80,
                '<span class="plan-tag">%s</span>' % esc(tag) if tag else "",
                esc(name),
                esc(section.get("text")),
                features,
            )
        )
    return '<div class="grid grid-3 pricing">%s</div>' % "".join(plans)


def _inner_body(slug, page, spec, products, images, pages=()):
    low = (slug or "").lower()
    if "contact" in low:
        return _page_hero(page, images) + _contact_block()
    body = _page_hero(page, images)
    if "gallery" in low or "portfolio" in low:
        body += _gallery(images)
    if any(word in low for word in ("program", "service", "product", "menu", "class", "treatment", "package")):
        body += _products(products, images, spec.get("category") or "")
    if any(word in low for word in ("membership", "pricing", "plan")):
        body += '<section class="section section-alt"><div class="container">%s</div></section>' % _pricing_block(page)
    if "blog" in low or "news" in low:
        body += _section("Latest articles", _blog_block(page))
    if page.get("sections"):
        body += _section("What to expect", _cards(page.get("sections")))
    body += _bullets(page.get("bullets"))
    body += (
        '<section class="cta-band"><div class="container">'
        '<h2>%s</h2><a class="btn btn-light" href="%s">Talk to us</a>'
        '</div></section>'
        % (
            esc(spec.get("hero_title") or "Ready to start?"),
            _link_for(list(pages), "contact", fallback="index.html#top"),
        )
    )
    return body


def _home_body(spec, products, images, pages=()):
    pages = list(pages)
    contact_href = _link_for(pages, "contact", fallback="index.html#top")
    about_href = _link_for(pages, "about", "story", fallback="index.html#top")
    body = _hero(spec, images, contact_href=contact_href)
    about_pic = images.get("about") or ""
    about = (
        '<section class="section"><div class="container about-grid">'
        '<div><span class="eyebrow">About us</span><h2>%s</h2><p>%s</p>'
        '<a class="text-link" href="%s">Learn more →</a></div>'
        '<div class="about-media">%s</div></div></section>'
        % (
            esc(spec.get("about_title")),
            esc(spec.get("about_text")),
            about_href,
            '<img src="%s" alt="About" loading="lazy">' % esc(about_pic)
            if about_pic
            else "",
        )
    )
    body += about
    body += _section("Why choose us", _cards(spec.get("sections")))
    body += _products(products, images, spec.get("category") or "")
    # Only show a gallery when the prompt asked for a gallery/portfolio page.
    if any(
        word in (page.get("slug") or "").lower()
        for page in pages for word in ("gallery", "portfolio")
    ):
        body += _gallery(images)
    body += (
        '<section class="cta-band"><div class="container">'
        '<h2>%s</h2><p>%s</p>'
        '<a class="btn btn-light" href="%s">Get in touch</a></div></section>'
        % (
            esc(spec.get("hero_title")),
            esc(spec.get("hero_subtitle")),
            contact_href,
        )
    )
    return body


def _html(title, brand, header, body, footer, spec, page_name):
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>%s · %s</title>'
        '<meta name="description" content="%s">'
        '<link rel="stylesheet" href="assets/style.css"></head>'
        '<body class="page-%s">%s<main>%s</main>%s'
        '<script src="assets/app.js"></script></body></html>'
        % (
            esc(title),
            esc(brand),
            esc(spec.get("hero_subtitle")),
            esc(page_name),
            header,
            body,
            footer,
        )
    )


def _style_css(spec):
    primary = str(spec.get("primary_color") or "#e11d2e")[:16]
    accent = str(spec.get("accent_color") or "#f4f4f5")[:16]
    return """/* Generated site stylesheet */
:root{
  --primary:%s;
  --accent:%s;
  --ink:#0d1016;
  --ink-soft:#171b24;
  --paper:#ffffff;
  --muted:#6b7280;
  --line:rgba(13,16,22,.10);
  --radius:18px;
  --shadow:0 18px 50px rgba(10,12,18,.14);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font-family:"Inter","Segoe UI",system-ui,-apple-system,sans-serif;
  color:var(--ink);background:var(--paper);line-height:1.65;
  -webkit-font-smoothing:antialiased}
img{max-width:100%%;display:block}
a{color:inherit;text-decoration:none}
.container{width:min(1180px,92%%);margin:0 auto}
.narrow{width:min(860px,92%%)}
.muted{color:var(--muted)}
.eyebrow{display:inline-block;font-size:.78rem;font-weight:700;letter-spacing:.18em;
  text-transform:uppercase;color:var(--primary);margin-bottom:14px}
h1,h2,h3,h4{font-family:"Archivo","Segoe UI",system-ui,sans-serif;
  line-height:1.08;letter-spacing:-.02em;margin:0 0 14px}
h1{font-size:clamp(2.4rem,6vw,4.6rem);text-transform:uppercase}
h2{font-size:clamp(1.7rem,3.6vw,2.8rem);text-transform:uppercase}
h3{font-size:1.25rem}
.lead{font-size:clamp(1rem,1.6vw,1.2rem);max-width:62ch}
.site-header{position:sticky;top:0;z-index:50;background:rgba(13,16,22,.92);
  backdrop-filter:blur(14px);border-bottom:1px solid rgba(255,255,255,.08)}
.header-inner{display:flex;align-items:center;justify-content:space-between;
  gap:24px;min-height:76px}
.brand{font-family:"Archivo",system-ui,sans-serif;font-weight:800;
  font-size:1.15rem;letter-spacing:.06em;text-transform:uppercase;color:#fff}
.site-nav{display:flex;align-items:center;gap:22px}
.site-nav a{color:rgba(255,255,255,.82);font-size:.92rem;font-weight:600;
  padding:6px 0;border-bottom:2px solid transparent;transition:.2s}
.site-nav a:hover,.site-nav a.active{color:#fff;border-color:var(--primary)}
.nav-cta{background:var(--primary);color:#fff!important;padding:10px 18px!important;
  border-radius:999px;border:0!important}
.nav-toggle{display:none;background:none;border:0;cursor:pointer;padding:8px}
.nav-toggle span{display:block;width:24px;height:2px;background:#fff;margin:5px 0;
  transition:.2s}
.hero{position:relative;background-size:cover;background-position:center;
  background-color:var(--ink);color:#fff;min-height:78vh;display:flex;
  align-items:center;padding:110px 0 90px}
.hero-compact{min-height:46vh;padding:80px 0 60px}
.hero-inner{position:relative;max-width:900px}
.hero .lead{color:rgba(255,255,255,.82)}
.hero-actions{display:flex;gap:14px;flex-wrap:wrap;margin-top:28px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;
  padding:14px 26px;border-radius:999px;font-weight:700;font-size:.95rem;
  border:1px solid transparent;transition:transform .2s,box-shadow .2s,background .2s}
.btn:hover{transform:translateY(-2px);box-shadow:var(--shadow)}
.btn-primary{background:var(--primary);color:#fff}
.btn-ghost{background:transparent;color:#fff;border-color:rgba(255,255,255,.4)}
.btn-light{background:#fff;color:var(--ink)}
.section{padding:84px 0}
.section-alt{background:var(--accent)}
.section-head{max-width:720px;margin-bottom:38px}
.grid{display:grid;gap:24px}
.grid-3{grid-template-columns:repeat(3,minmax(0,1fr))}
.card{background:#fff;border:1px solid var(--line);border-radius:var(--radius);
  padding:28px;transition:transform .25s,box-shadow .25s}
.card:hover{transform:translateY(-6px);box-shadow:var(--shadow)}
.card-kicker{font-size:.75rem;font-weight:800;letter-spacing:.2em;color:var(--primary)}
.card h3{margin-top:10px}
.about-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:48px;align-items:center}
.about-media img{border-radius:var(--radius);box-shadow:var(--shadow);width:100%%;
  height:100%%;object-fit:cover}
.product{background:#fff;border:1px solid var(--line);border-radius:var(--radius);
  overflow:hidden;transition:transform .25s,box-shadow .25s}
.product:hover{transform:translateY(-6px);box-shadow:var(--shadow)}
.product-media img{width:100%%;height:230px;object-fit:cover}
.product-body{padding:22px}
.price{display:inline-block;margin-top:12px;font-weight:800;color:var(--primary)}
.gallery{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
.gallery-item{margin:0;border-radius:14px;overflow:hidden;background:var(--ink-soft)}
.gallery-item img{width:100%%;height:190px;object-fit:cover;transition:transform .4s}
.gallery-item:hover img{transform:scale(1.05)}
.page-hero{background-color:var(--ink);background-size:cover;background-position:center;
  color:#fff;padding:100px 0 70px}
.page-hero h1{font-size:clamp(2rem,4.6vw,3.6rem)}
.page-hero .lead{color:rgba(255,255,255,.8)}
.checklist{list-style:none;padding:0;display:grid;grid-template-columns:1fr 1fr;gap:14px}
.checklist li{padding:16px 18px 16px 48px;background:var(--accent);border-radius:12px;
  position:relative;font-weight:600}
.checklist li::before{content:"✓";position:absolute;left:18px;color:var(--primary);
  font-weight:900}
.pricing .plan{background:#fff;border:1px solid var(--line);border-radius:var(--radius);
  padding:32px;display:flex;flex-direction:column;gap:12px}
.plan-featured{background:var(--ink);color:#fff;transform:translateY(-8px)}
.plan-featured .muted,.plan-featured li{color:rgba(255,255,255,.82)}
.plan ul{list-style:none;padding:0;margin:8px 0 18px;display:grid;gap:8px}
.plan li::before{content:"•";color:var(--primary);margin-right:8px}
.plan-tag{font-size:.72rem;text-transform:uppercase;letter-spacing:.16em;
  color:var(--primary);font-weight:800}
.post{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:26px}
.post-date{font-size:.75rem;letter-spacing:.16em;text-transform:uppercase;color:var(--primary)}
.text-link{color:var(--primary);font-weight:700}
.contact-grid{display:grid;grid-template-columns:1fr 1fr;gap:48px;align-items:start}
.contact-form{display:grid;gap:16px;background:var(--accent);padding:28px;border-radius:var(--radius)}
.contact-form label{display:grid;gap:8px;font-weight:600;font-size:.9rem}
.contact-form input,.contact-form textarea{width:100%%;padding:13px 14px;border-radius:10px;
  border:1px solid var(--line);font:inherit;background:#fff}
.map-placeholder{margin-top:22px;height:200px;border-radius:var(--radius);
  background:linear-gradient(135deg,var(--ink),var(--ink-soft));color:#fff;
  display:flex;align-items:center;justify-content:center;font-weight:800;
  letter-spacing:.2em;text-transform:uppercase}
.cta-band{background:var(--primary);color:#fff;padding:70px 0;text-align:center}
.cta-band h2{color:#fff}
.site-footer{background:var(--ink);color:#fff;padding:64px 0 26px}
.footer-grid{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:40px}
.footer-grid h4{font-size:.8rem;letter-spacing:.16em;text-transform:uppercase;
  color:rgba(255,255,255,.55)}
.footer-links{display:grid;gap:8px}
.footer-links a{color:rgba(255,255,255,.78)}
.footer-bottom{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;
  margin-top:44px;padding-top:20px;border-top:1px solid rgba(255,255,255,.12);
  color:rgba(255,255,255,.55);font-size:.85rem}
.reveal{opacity:0;transform:translateY(18px);transition:opacity .6s ease,transform .6s ease;
  transition-delay:var(--delay,0ms)}
.reveal.is-visible{opacity:1;transform:none}
@media(max-width:960px){
  .grid-3{grid-template-columns:1fr 1fr}
  .gallery{grid-template-columns:1fr 1fr}
  .about-grid,.contact-grid,.footer-grid{grid-template-columns:1fr}
}
@media(max-width:700px){
  .nav-toggle{display:block}
  .site-nav{position:absolute;top:76px;left:0;right:0;background:var(--ink);
    flex-direction:column;align-items:flex-start;padding:18px 6%%;gap:14px;
    display:none;border-bottom:1px solid rgba(255,255,255,.1)}
  .site-nav.open{display:flex}
  .grid-3,.gallery,.checklist{grid-template-columns:1fr}
  .section{padding:60px 0}
  .hero{min-height:64vh}
}
""" % (primary, accent)


def _app_js():
    return """(function () {
  var toggle = document.querySelector('.nav-toggle');
  var nav = document.querySelector('.site-nav');
  if (toggle && nav) {
    toggle.addEventListener('click', function () {
      var open = nav.classList.toggle('open');
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    nav.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () { nav.classList.remove('open'); });
    });
  }
  var nodes = document.querySelectorAll('.reveal');
  if (!('IntersectionObserver' in window)) {
    nodes.forEach(function (n) { n.classList.add('is-visible'); });
    return;
  }
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (entry.isIntersecting) {
        entry.target.classList.add('is-visible');
        io.unobserve(entry.target);
      }
    });
  }, { threshold: 0.12 });
  nodes.forEach(function (n) { io.observe(n); });
})();
"""


def build_site(root, brand, spec, pages, contents, images, products=None):
    """Write index.html + one file per requested page + assets. Returns the
    list of files written. pages: [{'title','slug'}], Home first."""
    os.makedirs(os.path.join(root, "assets"), exist_ok=True)
    products = products or []
    files = []

    with open(os.path.join(root, "assets", "style.css"), "w", encoding="utf-8") as f:
        f.write(_style_css(spec))
    files.append("assets/style.css")
    with open(os.path.join(root, "assets", "app.js"), "w", encoding="utf-8") as f:
        f.write(_app_js())
    files.append("assets/app.js")

    for page in pages:
        slug = page.get("slug") or "/"
        is_home = slug == "/"
        title = page.get("title") or brand
        content = contents.get(slug) or {}
        header = _nav(pages, slug, brand)
        footer = _footer(pages, brand, spec)
        if is_home:
            body = _home_body(spec, products, images, pages)
            page_name = "home"
        else:
            merged = {
                "title": content.get("title") or title,
                "intro": content.get("intro") or "",
                "sections": content.get("sections") or [],
                "bullets": content.get("bullets") or [],
            }
            body = _inner_body(slug, merged, spec, products, images, pages)
            page_name = slug.strip("/") or "page"
        document = _html(title, brand, header, body, footer, spec, page_name)
        name = page_file(slug)
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(document)
        files.append(name)
    return files


def save_image(b64_data, target):
    """Decode an OpenAI base64 image, compress it and write it to target."""
    import base64
    import io

    raw = base64.b64decode(b64_data)
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((1200, 1200))
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=82, optimize=True)
        raw = buffer.getvalue()
    except Exception:
        pass
    with open(target, "wb") as f:
        f.write(raw)
    return target


# Injected into every served HTML page (old and new sites alike), so an
# already-built site keeps an "Edit with AI" option without changing its
# saved files.
_AI_EDIT_WIDGET = """
<style>
#aiEditBtn{position:fixed;right:22px;bottom:22px;z-index:9999;border:0;
 cursor:pointer;padding:13px 20px;border-radius:999px;background:#714B67;
 color:#fff;font:600 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;
 box-shadow:0 12px 34px rgba(10,12,18,.28);letter-spacing:.01em}
#aiEditBtn:hover{background:#5a3b53}
#aiEditBox{position:fixed;right:22px;bottom:82px;z-index:9999;width:min(380px,calc(100vw - 44px));
 display:none;background:#fff;color:#1d2027;border-radius:16px;padding:18px;
 box-shadow:0 24px 60px rgba(10,12,18,.3);border:1px solid rgba(0,0,0,.08);
 font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
#aiEditBox.open{display:block}
#aiEditBox h4{margin:0 0 6px;font-size:16px}
#aiEditBox p{margin:0 0 12px;color:#6b7280;font-size:13px}
#aiEditBox textarea{width:100%;min-height:96px;resize:vertical;box-sizing:border-box;
 padding:11px 12px;border:1px solid #d6d9df;border-radius:10px;font:inherit}
#aiEditActions{display:flex;gap:8px;align-items:center;margin-top:12px}
#aiEditActions button{border:0;border-radius:999px;padding:10px 16px;cursor:pointer;
 font:600 13px/1 system-ui,sans-serif}
#aiEditSend{background:#714B67;color:#fff}
#aiEditCancel{background:#eef0f3;color:#333}
#aiEditStatus{flex:1;color:#6b7280;font-size:12px;min-width:70px}
</style>
<button id="aiEditBtn" type="button">✦ Edit with AI</button>
<div id="aiEditBox" role="dialog" aria-label="Edit this website with AI">
<h4>Edit with AI</h4>
<p>Tell us what to change, e.g. “add a Testimonials page and change the hero headline to Train Like a Pro”.</p>
<textarea id="aiEditPrompt" placeholder="Describe the change…"></textarea>
<div id="aiEditActions">
<button id="aiEditSend" type="button">Apply</button>
<button id="aiEditCancel" type="button">Cancel</button>
<span id="aiEditStatus"></span>
</div>
</div>
<script>
(function(){
  var DB=__DB__, btn=document.getElementById('aiEditBtn'),
      box=document.getElementById('aiEditBox'),
      field=document.getElementById('aiEditPrompt'),
      send=document.getElementById('aiEditSend'),
      cancel=document.getElementById('aiEditCancel'),
      status=document.getElementById('aiEditStatus');
  if(!btn||!box) return;
  function close(){box.classList.remove('open');}
  btn.addEventListener('click',function(){box.classList.toggle('open');if(box.classList.contains('open'))field.focus();});
  cancel.addEventListener('click',close);
  document.addEventListener('keydown',function(e){if(e.key==='Escape')close();});
  send.addEventListener('click',function(){
    var text=(field.value||'').trim();
    if(!text){status.textContent='Write what to change first.';return;}
    status.textContent='Updating…';send.disabled=true;
    fetch('/site/'+encodeURIComponent(DB)+'/ai-edit',{
      method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'prompt='+encodeURIComponent(text)
    }).then(function(r){return r.json();}).then(function(d){
      if(d&&d.ok){status.textContent=d.message||'Done!';
        setTimeout(function(){location.reload();},900);}
      else{status.textContent=(d&&d.error)||'Could not update.';send.disabled=false;}
    }).catch(function(e){status.textContent='Error: '+e.message;send.disabled=false;});
  });
})();
</script>
"""


def inject_editor(body, dbname):
    """Add the Edit with AI widget to a served HTML page."""
    import json

    text = body.decode("utf-8", errors="replace")
    if "Edit with AI" in text or "</body>" not in text:
        return body
    widget = _AI_EDIT_WIDGET.replace("__DB__", json.dumps(dbname or ""))
    text = text.replace("</body>", widget + "</body>", 1)
    return text.encode("utf-8")

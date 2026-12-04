"""AI Builder: describe your business, get a ready Odoo.

A fully local "AI": the prompt is matched against keyword rules for the
45 trial apps (no cloud call, works offline), the picked apps ride along
to the demo instance's /demo/go, and the visitor watches the usual
odoo.com-style build animation before landing in the finished database.
"""

import json
import logging
import re
from pathlib import Path
from urllib.parse import urlencode

from odoo import http
from odoo.http import request

from odoo.addons.odoo_com_my.mirror.fetcher import _inject_livechat_shim

_logger = logging.getLogger(__name__)

# Project root (…/odoo-app) holds the optional .env with the OpenAI key.
_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Display names of the 45 trial apps (same names the trial page shows).
APP_TITLES = {
    "app_website": "Website",
    "app_website_sale": "eCommerce",
    "app_website_blog": "Blog",
    "app_website_forum": "Forum",
    "app_website_slides": "eLearning",
    "app_website_event": "Events",
    "app_crm": "CRM",
    "app_sale_management": "Sales",
    "app_account": "Invoicing",
    "app_stock": "Inventory",
    "app_project": "Project",
    "app_purchase": "Purchase",
    "app_mrp": "Manufacturing",
    "app_point_of_sale": "Point of Sale",
    "app_pos_restaurant": "Restaurant",
    "app_survey": "Survey",
    "app_mass_mailing": "Email Marketing",
    "app_mass_mailing_sms": "SMS Marketing",
    "app_timesheet_grid": "Timesheets",
    "app_fleet": "Fleet",
    "app_maintenance": "Maintenance",
    "app_repair": "Repair",
    "app_hr": "Employees",
    "app_hr_recruitment": "Recruitment",
    "app_hr_attendance": "Attendances",
    "app_hr_holidays": "Time Off",
    "app_hr_expense": "Expenses",
    "app_helpdesk": "Helpdesk",
    "app_knowledge": "Knowledge",
    "app_documents": "Documents",
    "app_planning": "Planning",
    "app_approvals": "Approvals",
    "app_sign": "Sign",
    "app_sale_subscription": "Subscriptions",
    "app_sale_renting": "Rental",
    "app_planning_field_service": "Field Service",
    "app_appointment": "Appointments",
    "app_quality_control": "Quality",
    "app_social": "Social Marketing",
    "app_hr_appraisal": "Appraisals",
    "app_hr_payroll": "Payroll",
    "app_accountant": "Accounting",
    "app_equity": "Equity",
    "app_esg": "ESG",
    "app_web_studio": "Studio",
}

# Prompt keywords per app. Multi-word phrases score higher than single
# words, so "online store" beats a stray "store" elsewhere.
_AI_RULES = [
    ("app_website_sale", [
        "ecommerce", "e-commerce", "online store", "online shop",
        "sell online", "online selling", "shopping cart", "checkout",
        "webshop", "online orders", "online ordering", "online shop",
    ]),
    ("app_website_blog", [
        "blog", "blogs", "blogging", "articles", "news page", "write posts",
    ]),
    ("app_website_forum", [
        "forum", "community", "discussion board", "q&a",
        "questions and answers",
    ]),
    ("app_website_slides", [
        "elearning", "e-learning", "online course", "online courses",
        "courses", "training", "lessons", "students", "school", "academy",
        "teach", "tutorial", "tutorials",
    ]),
    ("app_website_event", [
        "event", "events", "conference", "webinar", "webinars",
        "ticketing", "workshop", "expo", "event registration",
    ]),
    ("app_website", [
        "website", "web site", "landing page", "portfolio", "homepage",
        "web presence", "site",
    ]),
    ("app_crm", [
        "crm", "lead", "leads", "pipeline", "opportunities", "prospects",
        "customer relationship", "sales team", "follow up leads",
    ]),
    ("app_sale_management", [
        "quotation", "quotations", "quote", "quotes", "sales order",
        "sale orders", "sales management", "sell products", "sales",
    ]),
    ("app_sale_subscription", [
        "subscription", "subscriptions", "recurring", "membership",
        "memberships", "monthly plan",
    ]),
    ("app_sale_renting", [
        "rental", "renting", "rent", "lease", "leasing", "hire out",
        "rent out",
    ]),
    ("app_account", [
        "invoice", "invoices", "invoicing", "billing", "bill", "payments",
        "accounting", "finance", "financial", "tax", "taxes", "ledger",
    ]),
    ("app_accountant", [
        "full accounting", "accountant", "bookkeeping", "audit",
        "financial reports", "balance sheet", "profit and loss",
        "reconciliation",
    ]),
    ("app_hr_expense", [
        "expense", "expenses", "receipts", "reimbursement",
    ]),
    ("app_stock", [
        "inventory", "warehouse", "warehouses", "stock", "logistics",
        "delivery orders", "barcode", "storage",
    ]),
    ("app_purchase", [
        "purchase", "procurement", "vendors", "suppliers",
        "purchase orders", "buying",
    ]),
    ("app_mrp", [
        "manufacturing", "manufacture", "factory", "production",
        "assembly", "bill of materials", "bom", "work orders",
    ]),
    ("app_quality_control", [
        "quality", "quality control", "inspection", "inspections",
        "qa checks", "defects",
    ]),
    ("app_maintenance", [
        "maintenance", "servicing", "preventive maintenance",
        "equipment upkeep", "machine maintenance",
    ]),
    ("app_repair", [
        "repair", "repairs", "fixing", "workshop", "device repair",
        "phone repair", "watch repair", "after sales service",
    ]),
    ("app_pos_restaurant", [
        "restaurant", "cafe", "café", "bar", "pub", "bakery", "pizzeria",
        "food court", "kitchen", "dine", "dining", "menu", "waiter",
        "waiters", "tables", "food",
    ]),
    ("app_point_of_sale", [
        "pos", "point of sale", "retail", "cashier", "shop counter",
        "physical store", "brick and mortar", "boutique", "grocery",
        "supermarket",
    ]),
    ("app_mass_mailing", [
        "email marketing", "newsletter", "newsletters", "email campaign",
        "email campaigns", "mailing", "mass mailing",
    ]),
    ("app_mass_mailing_sms", [
        "sms marketing", "sms campaign", "text messages", "bulk sms", "sms",
    ]),
    ("app_survey", [
        "survey", "surveys", "feedback", "poll", "questionnaire",
        "form builder",
    ]),
    ("app_social", [
        "social media", "social marketing", "facebook posts", "instagram",
        "social posts", "linkedin",
    ]),
    ("app_project", [
        "project", "projects", "tasks", "task management", "agency",
        "freelance", "consulting", "milestones", "gantt",
    ]),
    ("app_timesheet_grid", [
        "timesheet", "timesheets", "time tracking", "billable hours",
        "track time",
    ]),
    ("app_planning_field_service", [
        "field service", "onsite", "on-site", "field technician",
        "site visits", "installation visits",
    ]),
    ("app_appointment", [
        "appointment", "appointments", "booking", "book online",
        "scheduling", "calendar booking", "salon", "spa", "barber",
        "clinic", "dentist", "doctor", "consultation", "reservation",
        "reservations",
    ]),
    ("app_fleet", [
        "fleet", "vehicles", "vehicle", "cars", "trucks", "drivers",
        "transport", "fuel logs", "odometer",
    ]),
    ("app_hr", [
        "hr", "employees", "employee", "human resources", "staff",
        "workforce", "people management",
    ]),
    ("app_hr_recruitment", [
        "recruitment", "hiring", "recruit", "job applicants", "candidates",
        "applicants", "vacancies", "job offers", "interviews",
    ]),
    ("app_hr_attendance", [
        "attendance", "check in", "check-in", "clock in", "clock-in",
        "time attendance", "biometric",
    ]),
    ("app_hr_holidays", [
        "time off", "leave", "leaves", "vacation", "holidays", "pto",
        "absence", "day off",
    ]),
    ("app_hr_appraisal", [
        "appraisal", "appraisals", "performance review",
        "performance management", "employee evaluation",
    ]),
    ("app_hr_payroll", [
        "payroll", "salary", "salaries", "payslip", "payslips", "wages",
        "compensation",
    ]),
    ("app_planning", [
        "planning", "shifts", "shift planning", "staff scheduling",
        "rota", "roster", "schedule employees",
    ]),
    ("app_approvals", [
        "approval", "approvals", "approve requests", "request approval",
        "approval workflow",
    ]),
    ("app_helpdesk", [
        "helpdesk", "help desk", "support", "support tickets", "tickets",
        "customer support", "service desk", "sla",
    ]),
    ("app_knowledge", [
        "knowledge", "wiki", "internal docs", "documentation",
        "knowledge base", "playbook", "sops",
    ]),
    ("app_documents", [
        "documents", "document management", "dms", "file management",
        "digital filing",
    ]),
    ("app_sign", [
        "signature", "e-signature", "esign", "sign documents",
        "digital signature", "sign contracts", "contracts signing",
    ]),
    ("app_equity", [
        "equity", "shares", "shareholders", "cap table", "investors",
        "stock options",
    ]),
    ("app_esg", [
        "esg", "sustainability", "carbon", "emissions", "environmental",
        "green reporting",
    ]),
    ("app_web_studio", [
        "studio", "customize", "custom app", "custom module", "low code",
        "no code", "custom fields", "custom views",
    ]),
]

_KEYWORD_RE = {
    (key, word): re.compile(
        r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])"
    )
    for key, words in _AI_RULES
    for word in words
}

_MAX_APPS = 12

_COMPANY_RE = re.compile(
    r"(?:called|named|name is|naam)\s+[\"']?([A-Za-z0-9][\w&' -]{1,50})",
    re.IGNORECASE,
)
_COMPANY_CUT_RE = re.compile(
    r"\s+(?:and|with|that|which|for|to|in|on|we|i|where|so|but)\b",
    re.IGNORECASE,
)


def _with_companions(picked, text):
    """Strict mode: keep exactly what the prompt asked for - no companion
    apps are added. Nothing extra is created."""
    picked = [k for k in picked if k in APP_TITLES]
    if not picked:
        picked = ["app_website"]
    # Website first when present: it is the shell the other apps plug into.
    if "app_website" in picked:
        picked.remove("app_website")
        picked.insert(0, "app_website")
    return picked[:_MAX_APPS]


def _ai_pick_apps(prompt):
    """Score the prompt against the keyword rules and return the winning
    app keys, most relevant first, with the obvious companions added
    (eCommerce needs Website, Restaurant needs Point of Sale, ...)."""
    text = " " + (prompt or "").lower() + " "
    scores = {}
    for key, words in _AI_RULES:
        for word in words:
            if _KEYWORD_RE[(key, word)].search(text):
                scores[key] = scores.get(key, 0) + (3 if " " in word else 1)
    ranked = sorted(scores, key=lambda k: (-scores[k], k))[:_MAX_APPS]
    return _with_companions(ranked, text)


def _load_env():
    """KEY=VALUE pairs from the project's .env (re-read on every call, so
    adding the key needs no server restart)."""
    env = {}
    try:
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return env


_APPS_SPEC = "\n".join(f"{key} = {title}" for key, title in APP_TITLES.items())

_OPENAI_SYSTEM = (
    "You configure Odoo trial databases. From the user's business description, "
    "pick the apps they need from this list of 45 (reply with the exact keys):\n"
    + _APPS_SPEC
    + "\n\nRules:\n"
    "- Pick 1 to 12 apps, most relevant first.\n"
    "- Include app_website whenever the business needs a public site or any "
    "online presence (online shop, online booking, online ordering, ...).\n"
    "- Pick ONLY the apps directly required by the description. Never add "
    "CRM, Sales, HR or Accounting as generic business apps: add app_crm only "
    "when the prompt mentions leads, pipeline, prospects or customer "
    "relationship management.\n"
    "- If the user mentions a company or business name, extract it.\n"
    '- Also detect EVERY website page requested. Reply with ONLY JSON: '
    '{"apps": ["app_...", ...], "company": "<name or empty>", '
    '"pages": [{"title": "Home", "slug": "/"}, ...], "page_count": N}. '
    "Only include pages explicitly requested; never invent extra pages.\n"
)

# prompt -> (apps, company): the live suggest box re-asks on every keystroke,
# the cache keeps that from hammering the API.
_OPENAI_CACHE = {}


def _ai_pick_apps_openai(prompt, api_key, model):
    """Ask OpenAI which of the 45 apps fit the prompt. Raises on any
    failure - the caller falls back to the local parser."""
    import requests

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _OPENAI_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    # gpt-5/6 and the o-series renamed max_tokens and only accept the
    # default temperature; the gpt-4 family still takes the old params.
    if re.match(r"(gpt-[5-9]|o\d)", model):
        payload["max_completion_tokens"] = 500
    else:
        payload["max_tokens"] = 300
        payload["temperature"] = 0
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
        timeout=30,
    )
    if resp.status_code in (400, 404):
        # Some models reject response_format/temperature; an unknown model
        # returns 404. Retry plain, then with a known-good model.
        for drop in ("response_format", "temperature"):
            payload.pop(drop, None)
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=30,
        )
        if resp.status_code == 404 and model != "gpt-4o-mini":
            payload["model"] = "gpt-4o-mini"
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
                timeout=30,
            )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    try:
        data = json.loads(content)
    except ValueError:
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise
        data = json.loads(match.group(0))
    apps = [a for a in data.get("apps", []) if a in APP_TITLES]
    if not apps:
        raise ValueError("OpenAI returned no valid app keys")
    # A blog PAGE does not require the backend Blog app; honour frontend-only
    # and "no backend" prompts.
    if re.search(
        r"no backend|frontend only|frontend website|only the frontend|"
        r"do not create backend|do not create.{0,20}backend|no blog app|no extra",
        prompt or "", re.I,
    ):
        apps = [a for a in apps if a != "app_website_blog"] or ["app_website"]
    company = str(data.get("company") or "").strip()[:40]
    text = " " + (prompt or "").lower() + " "
    return _with_companions(apps[:_MAX_APPS], text), company


def _ai_pages_openai(prompt, api_key, model):
    """Ask OpenAI which website pages are requested. Returns a list of
    {title, slug}; empty if none. Never invents extra pages."""
    import requests

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": (
                "Detect every website page requested in the user's prompt. "
                'Reply ONLY JSON: {"pages": [{"title": "Home", "slug": "/"}, '
                '...], "page_count": N}. Only explicitly requested pages; '
                "never invent extras."
            )},
            {"role": "user", "content": prompt or ""},
        ],
        "response_format": {"type": "json_object"},
    }
    if re.match(r"(gpt-[5-9]|o\d)", model):
        payload["max_completion_tokens"] = 800
    else:
        payload["max_tokens"] = 600
        payload["temperature"] = 0
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload, timeout=30,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    try:
        data = json.loads(content)
    except ValueError:
        match = re.search(r"\{.*\}", content, re.S)
        data = json.loads(match.group(0)) if match else {}
    pages = data.get("pages") or []
    out = []
    for p in pages:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title") or "").strip()
        slug = str(p.get("slug") or "").strip()
        if title:
            out.append({"title": title, "slug": slug or ("/" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"))})
    return out


def _extract_company(prompt):
    m = _COMPANY_RE.search(prompt or "")
    if not m:
        return ""
    candidate = _COMPANY_CUT_RE.split(m.group(1))[0]
    return candidate.strip(" ,.'-")[:40]


def _ai_domain(company):
    """A free database name for the company, unique across the used-domain
    registry and the databases that already exist on this cluster."""
    import odoo.modules.db

    from odoo.addons.odoo_com_my.controllers import mirror as _mirror

    base = _mirror._slug(company)
    if len(base) < 4:
        base = f"{base}-odoo"[:50]
    taken = (
        _mirror._trial_used_domains()
        | _mirror._TRIAL_RESERVED_DOMAINS
        | set(odoo.modules.db.list_dbs(force=True))
    )
    candidate, n = base, 1
    while candidate in taken or not _mirror._TRIAL_DB_NAME_REGEX.match(candidate):
        n += 1
        candidate = f"{base}-{n}"
    return candidate


def _ai_suggestion(prompt, company=""):
    """Pick apps + company for a prompt. Uses OpenAI when .env has a key,
    the built-in keyword parser otherwise (or when the API is unreachable).
    """
    prompt = (prompt or "").strip()
    apps = None
    extracted = ""
    source = "local"
    env = _load_env()
    api_key = env.get("OPENAI_API_KEY", "")
    if api_key and prompt:
        model = env.get("OPENAI_MODEL") or "gpt-4o-mini"
        cached = _OPENAI_CACHE.get(prompt)
        if cached:
            apps, extracted = cached
            source = "openai"
        else:
            try:
                apps, extracted = _ai_pick_apps_openai(prompt, api_key, model)
                if len(_OPENAI_CACHE) > 300:
                    _OPENAI_CACHE.clear()
                _OPENAI_CACHE[prompt] = (apps, extracted)
                source = "openai"
            except Exception:
                _logger.info(
                    "ai_builder: OpenAI unavailable, using the local parser",
                    exc_info=True,
                )
    if apps is None:
        apps = _ai_pick_apps(prompt)
    company = (company or "").strip() or extracted or _extract_company(prompt)
    result = {
        "apps": [{"key": k, "title": APP_TITLES.get(k, k)} for k in apps],
        "company": company,
        "source": source,
    }
    # Page detection: OpenAI first, local parser fallback. Report the count.
    pages = []
    if api_key and prompt:
        try:
            pages = _ai_pages_openai(prompt, api_key, model)
        except Exception:
            _logger.info("ai_builder: OpenAI page detection failed", exc_info=True)
    if not pages:
        try:
            from odoo.addons.local_demo.controllers.main import _extract_requested_pages
            pages = _extract_requested_pages(prompt)
        except Exception:
            pages = []
    if pages:
        result["pages"] = pages
        result["page_count"] = len(pages)
    else:
        result["page_count"] = 0
    if prompt:
        result["domain"] = _ai_domain(company or "My Company")
    return result


# "AI Builder" button injected at the top of the mirrored trial page, above
# the app grid: the fast path for people who would rather describe their
# business than tick 45 checkboxes.
_AI_BUILDER_BUTTON = (
    '<div class="o_ai_builder_cta mt-4 mb-2">'
    '<a href="/ai-builder" style="display:inline-flex;align-items:center;'
    'gap:.5rem;background:linear-gradient(135deg,#714B67,#a86aa4);'
    'color:#fff;border-radius:50rem;padding:.75rem 2rem;font-weight:600;'
    'font-size:1.05rem;text-decoration:none;'
    'box-shadow:0 6px 18px rgba(113,75,103,.35);">'
    '<span style="font-size:1.15rem;">&#10024;</span> AI Builder</a>'
    '<div style="font-size:.9rem;color:#6c757d;margin-top:.6rem;">'
    'Describe your business in one line &mdash; OpenAI picks the apps, '
    'writes the content and builds your site.</div>'
    '</div>'
)


def inject_ai_builder_button(body: bytes) -> bytes:
    if b"o_ai_builder_cta" in body or b"o_trial_step_1" not in body:
        return body
    text = body.decode("utf-8", errors="replace")
    anchor = '<h6 class="mb-0">Free instant access. No credit card required.</h6>'
    if anchor not in text:
        return body
    text = text.replace(anchor, anchor + _AI_BUILDER_BUTTON, 1)
    return text.encode("utf-8")


# "Build with AI Builder" pill on the mirrored odoo.com homepage, placed in
# the hero row beside "Start now - It's free" and "Meet an advisor".
_INLINE_AI_STYLE = (
    '<style>'
    '#o_home_ai_inline{background:linear-gradient(135deg,#714B67,#a86aa4);'
    'color:#fff!important;border:0;font-weight:600;'
    'box-shadow:0 4px 14px rgba(113,75,103,.35);transition:transform .16s ease,'
    'box-shadow .16s ease}'
    '#o_home_ai_inline:hover{color:#fff!important;transform:translateY(-2px);'
    'box-shadow:0 8px 20px rgba(113,75,103,.5);'
    'background:linear-gradient(135deg,#714B67,#a86aa4)!important}'
    '#o_home_ai_inline .spark{margin-right:.4rem}'
    '</style>'
)
_INLINE_AI_BUTTON = (
    '<a id="o_home_ai_inline" class="btn mb-2 me-3" href="/ai-builder" '
    'aria-label="Build a website with AI Builder">'
    '<span class="spark">&#10024;</span>Build with AI Builder</a>'
)

# Hero CTA pair "Start now - It's free" + "Meet an advisor"; allow any
# absolute local host in the href and any spacing.
_HERO_START_RE = re.compile(
    r'<a href="[^"]*/trial" class="btn btn-primary mb-2 me-3">'
    r'\s*Start now.*?</a>',
    re.S,
)
# Header "Try it free" button (fallback placement).
_HEADER_TRIAL_RE = re.compile(
    r'<a class="btn btn-primary btn-sm text-nowrap trial_link"[^>]*>'
    r'\s*Try it free\s*</a>',
    re.S | re.I,
)


def inject_home_ai_button(body: bytes) -> bytes:
    """Add the AI Builder entry point to the mirrored odoo.com homepage,
    right next to the "Try it free"/"Start now" and "Meet an advisor"
    buttons instead of a floating pill."""
    if b"o_home_ai_inline" in body:
        return body
    text = body.decode("utf-8", errors="replace")
    for pattern in (_HERO_START_RE, _HEADER_TRIAL_RE):
        match = pattern.search(text)
        if match:
            text = (
                _INLINE_AI_STYLE
                + text[:match.end()]
                + _INLINE_AI_BUTTON
                + text[match.end():]
            )
            return text.encode("utf-8")
    return body


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>AI Builder | Odoo</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; background: #f6f7fa; color: #202325; }
nav { background: #fff; border-bottom: 1px solid #e9ecef; padding: 14px 32px; display: flex; align-items: center; justify-content: space-between; }
nav .logo { font-size: 22px; font-weight: 700; color: #714B67; text-decoration: none; }
nav .alt { color: #6c757d; font-size: 14px; text-decoration: none; }
nav .alt:hover { color: #714B67; }
main { max-width: 780px; margin: 48px auto; padding: 0 24px; }
.hero { text-align: center; margin-bottom: 28px; }
.hero h1 { font-size: 40px; font-weight: 700; margin: 0 0 10px; }
.hero h1 .spark { background: linear-gradient(135deg,#714B67,#a86aa4); -webkit-background-clip: text; background-clip: text; color: transparent; }
.hero p { color: #6c757d; font-size: 17px; margin: 0; }
.card { background: #fff; border: 1px solid #e9ecef; border-radius: 10px; padding: 28px; box-shadow: 0 1px 3px rgba(0,0,0,.04); }
textarea { width: 100%; min-height: 120px; padding: 14px; border: 1px solid #ced4da; border-radius: 8px; font-size: 15px; font-family: inherit; resize: vertical; }
textarea:focus, input:focus { outline: none; border-color: #714B67; box-shadow: 0 0 0 3px rgba(113,75,103,.15); }
label { display: block; font-size: 13px; font-weight: 600; color: #495057; margin: 18px 0 6px; }
input[type=text] { width: 100%; padding: 10px 12px; border: 1px solid #ced4da; border-radius: 6px; font-size: 14px; }
.examples { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.examples button { background: #f1f0f4; color: #495057; border: 1px solid #e0dde6; border-radius: 50rem; padding: 6px 14px; font-size: 13px; cursor: pointer; }
.examples button:hover { background: #e9d8e5; color: #714B67; }
.chips { margin-top: 20px; min-height: 34px; }
.chips .lbl { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .5px; color: #868e96; margin-bottom: 8px; }
.chip { display: inline-block; background: #e9d8e5; color: #714B67; border-radius: 50rem; padding: 5px 14px; font-size: 13px; font-weight: 600; margin: 0 6px 6px 0; }
.dbline { font-size: 13px; color: #6c757d; margin-top: 6px; }
.dbline b { color: #202325; }
.build { width: 100%; background: #714B67; color: #fff; border: none; padding: 15px; border-radius: 8px; font-size: 16px; font-weight: 700; cursor: pointer; margin-top: 24px; }
.build:hover { background: #5d3b55; }
.build:disabled { background: #b9a8b6; cursor: not-allowed; }
.note { color: #868e96; font-size: 12px; margin-top: 12px; text-align: center; }
</style>
</head>
<body>
<nav>
  <a class="logo" href="/">Odoo</a>
  <a class="alt" href="/trial">&larr; Choose apps manually</a>
</nav>
<main>
  <div class="hero">
    <h1><span class="spark">&#10024; AI Builder</span></h1>
    <p>Describe your business in one line. OpenAI picks the right apps, writes the content, creates the images and builds your site.</p>
  </div>
  <div class="card">
    <form id="ai-form" method="post" action="/ai-builder/build">
      <textarea id="prompt" name="prompt" placeholder="e.g. I run a restaurant called Bella Italia and I want a website with online ordering, plus invoicing for my accountant" autofocus></textarea>
      <div class="examples" id="examples">
        <button type="button">Modern furniture store UrbanNest, sell sofas chairs and tables online with delivery scheduling</button>
        <button type="button">Modern gym FitCore with class booking, membership plans and a fitness blog</button>
        <button type="button">Hair salon with online appointment booking and service packages</button>
        <button type="button">Restaurant with online ordering and a website</button>
        <button type="button">CRM for a real estate agency with lead pipeline and follow-ups</button>
      </div>
      <label for="template">Template <span style="font-weight:400;color:#868e96;">(new = create exactly what you say &middot; Odoo = use my local Odoo template, add nothing)</span></label>
      <select id="template" name="template" style="width:100%;padding:10px 12px;border:1px solid #ced4da;border-radius:6px;font-size:14px;font-family:inherit;background:#fff;">
        <option value="new" selected>New template &mdash; build exactly per my prompt</option>
        <option value="odoo">Use my local Odoo template &mdash; don't create from scratch</option>
      </select>
      <label for="company">Company name <span style="font-weight:400;color:#868e96;">(optional &mdash; AI can pick it from your text)</span></label>
      <input type="text" id="company" name="company" placeholder="Your company"/>
      <div class="chips" id="chips"></div>
      <div class="dbline" id="dbline"></div>
      <button class="build" id="build" type="submit" disabled>Build my Odoo</button>
      <div class="note">Powered by OpenAI &mdash; your apps, copy and images are generated for this exact business. The build takes about a minute.</div>
    </form>
  </div>
</main>
<script>
var promptEl = document.getElementById("prompt");
var companyEl = document.getElementById("company");
var chipsEl = document.getElementById("chips");
var dblineEl = document.getElementById("dbline");
var buildBtn = document.getElementById("build");
var timer = null;
function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
function suggest() {
  var p = promptEl.value.trim();
  if (!p) {
    chipsEl.innerHTML = "";
    dblineEl.textContent = "";
    buildBtn.disabled = true;
    return;
  }
  buildBtn.disabled = false;
  fetch("/ai-builder/suggest?prompt=" + encodeURIComponent(p) + "&company=" + encodeURIComponent(companyEl.value.trim()))
    .then(function (r) { return r.json(); })
    .then(function (data) {
      var html = '<div class="lbl">AI picked these apps'
        + (data.source === "openai"
          ? ' <span style="background:#10a37f;color:#fff;border-radius:8px;padding:1px 7px;font-size:10px;">OpenAI</span>'
          : ' <span style="background:#868e96;color:#fff;border-radius:8px;padding:1px 7px;font-size:10px;">local AI</span>')
        + '</div>';
      (data.apps || []).forEach(function (a) { html += '<span class="chip">' + esc(a.title) + "</span>"; });
      if (data.page_count) {
        html += '<div class="lbl" style="margin-top:12px">' + data.page_count + ' page' + (data.page_count > 1 ? 's' : '') + ' detected</div>';
        (data.pages || []).forEach(function (pg) { html += '<span class="chip" style="background:#f1f0f4;color:#495057">' + esc(pg.title) + "</span>"; });
      }
      chipsEl.innerHTML = html;
      var line = "";
      if (data.company) { line += "Company: <b>" + esc(data.company) + "</b> &middot; "; }
      if (data.domain) { line += "Your database: <b>" + esc(data.domain) + "</b>"; }
      dblineEl.innerHTML = line;
    })
    .catch(function () {});
}
function queue() { clearTimeout(timer); timer = setTimeout(suggest, 700); }
promptEl.addEventListener("input", queue);
companyEl.addEventListener("input", queue);
document.getElementById("examples").addEventListener("click", function (ev) {
  if (ev.target.tagName === "BUTTON") {
    promptEl.value = ev.target.textContent;
    suggest();
  }
});
document.getElementById("ai-form").addEventListener("submit", function (ev) {
  if (!promptEl.value.trim()) { ev.preventDefault(); }
  buildBtn.textContent = "Starting the build…";
});
</script>
</body>
</html>
"""


class OdooComAiBuilder(http.Controller):
    """AI Builder page + the local prompt parser behind it."""

    @http.route("/ai-builder", type="http", auth="public", website=True,
                sitemap=False, multilang=False)
    def ai_builder(self, **kw):
        return request.make_response(
            _inject_livechat_shim(_PAGE, request.httprequest.url_root),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    @http.route("/ai-builder/suggest", type="http", auth="public",
                sitemap=False)
    def ai_builder_suggest(self, prompt="", company="", **kw):
        return request.make_json_response(_ai_suggestion(prompt, company))

    @http.route("/ai-builder/build", type="http", auth="public", website=True,
                sitemap=False, multilang=False, csrf=False, methods=["POST"])
    def ai_builder_build(self, prompt="", company="", **kw):
        prompt = (prompt or "").strip()
        if not prompt:
            return request.redirect("/ai-builder")
        from odoo.addons.odoo_com_my.controllers import mirror as _mirror

        suggestion = _ai_suggestion(prompt, company)
        apps = [a["key"] for a in suggestion["apps"]]
        company_name = suggestion["company"] or "My Company"
        domain = suggestion.get("domain") or _ai_domain(company_name)

        # Remember the domain like submit-trial does, so the trial page's
        # availability check sees it as taken from now on.
        used = _mirror._trial_used_domains()
        used.add(domain)
        request.env["ir.config_parameter"].sudo().set_str(
            _mirror._USED_DOMAINS_KEY, json.dumps(sorted(used))
        )

        params = {
            "domain": domain,
            "apps": ",".join(apps),
            "company": company_name,
            # Full auto: no configurator wizard, land on the finished site.
            "auto": "1",
            # The prompt rides along so the website content and demo
            # products can be generated for this exact business.
            "prompt": prompt,
            # new = create exactly per prompt; odoo = use local Odoo template,
            # add nothing.
            "template": (kw.get("template") or "new").strip().lower(),
        }
        user = request.env.user
        if user and not user._is_public():
            if user.name:
                params["name"] = user.name
            owner = (user.email or user.login or "").strip().lower()
            if owner:
                params["email"] = owner
        demo_url = _mirror._demo_url(domain)
        return request.redirect(f"{demo_url}?{urlencode(params)}", local=False)

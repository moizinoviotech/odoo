# Odoo for Your PC — Local odoo.com Replica

> A fully local, offline Odoo 20 environment that mirrors the odoo.com experience
> and adds an OpenAI-powered **AI Builder**. No cloud credits, no IAP calls,
> no external services — everything runs on your own machine.

---

## Table of contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Daily start](#daily-start)
- [Configuration](#configuration)
- [Users & credentials](#users--credentials)
- [AI Builder](#ai-builder)
- [Trial & standalone sites](#trial--standalone-sites)
- [Keeping it 100% local](#keeping-it-100-local)
- [Project layout](#project-layout)
- [Notable fixes](#notable-fixes)
- [Troubleshooting](#troubleshooting)
- [Security](#security)

---

## Overview

This project is a **local Odoo 20 (Community) clone** that reproduces odoo.com's
public pages, trial flow, and `/my/databases` portal on your own hardware, plus a
custom **AI Builder** that turns one line of natural language into a ready site.

Two servers run side by side:

| Service        | URL                        | Purpose                                                                 |
|----------------|----------------------------|-------------------------------------------------------------------------|
| Main site      | `http://127.0.0.1:8069`    | odoo.com clone (`db_name = odoo`), CRM, portal, `/trial`, `/my/databases`, **AI Builder** |
| Demo/trial site| `http://127.0.0.1:8070`    | Trial builder; one database or standalone static site per domain; server-wide `local_demo` |
| PostgreSQL     | `127.0.0.1:5432`           | Database (role `odoo` / `1234`)                                          |
| Mail sink      | `127.0.0.1:1025`           | Outgoing mail captured locally, never sent                              |
| pgAdmin 4      | separate                   | Optional; **not** bundled with Odoo                                     |

## Features

- **odoo.com-exact mirror** — homepage, apps, pricing, trial, portal, docs served
  locally (`odoo_com_my`); Turnstile disabled; local CSRF; local login reflection.
- **AI Builder** (`/ai-builder`) — natural-language → app picking, content,
  images, page detection, and a ready site; **OpenAI** with an automatic
  **offline local parser** fallback; **Edit with AI** after building.
- **AI Builder button** on the 8069 homepage hero, next to *Start now – It's
  free / Try it free* and *Meet an advisor*.
- **Live support chat (AI)** — an Odoo-style floating chat button on **every**
  page (`/`, `/ai-builder`, `/my`, `/my/databases`, `/trial`, login, mirrored
  pages). Replies come from **OpenAI** in an odoo.com-support tone; the open
  state and transcript survive reloads. Self-contained shadow-DOM widget, so
  mirrored odoo.com assets cannot remove it.
- **Trial flow** — pick from **45 apps**, or let AI pick (max 12 in one AI
  build; manual selection has no cap); per-domain databases; expiry cleanup.
- **Standalone static sites** — website-only `new` builds produce a pure
  HTML/CSS/JS site (no Odoo DB); still listed in `/my/databases`.
- **`new` vs `odoo` templates** — `new` = standalone / fresh; `odoo` = keep the
  local Odoo template pages **and** add pages detected in the prompt.
- **Enterprise apps** — 18 enterprise-only apps are provided locally by the
  `x_enterprise_apps` placeholder module (simplified, no real enterprise code).
- **Image handling** — generated images are compressed (JPEG, ≤1200 px, q≈82)
  to conserve disk.
- **Local-only** — no odoo.com writes, no credits, no IAP; cloud-billing
  modules are not installed; `iap.odoo.com` can be sinked via hosts.

## Architecture

```
Browser
  └── 8069 OdooComMirror + odoo_com_my   →  local odoo.com clone
        └── /ai-builder                  →  apps + content + images + pages
              └── 8070 local_demo        →  trial DB  OR  standalone static site
                    ├── PostgreSQL 16    →  one DB per trial
                    └── data/standalone/ →  static sites (HTML/CSS/JS + site.json)
```

### Custom addons (`custom-addons/`)

| Addon               | Role                                                                                 |
|---------------------|--------------------------------------------------------------------------------------|
| `odoo_com_my`       | Local odoo.com mirror, portal `/my`, trial page, app pages, docs, API proxy, **AI Builder**, **live support chat** |
| `local_demo`        | Trial builder (`/demo/*`), `/site/<dbname>`, `/ai-edit`, trial cleanup cron          |
| `x_enterprise_apps` | Simplified local editions of enterprise-only apps                                    |
| `local_custom`, `local_demo` hooks | Local data / bootstrap hooks                                          |

### AI Builder specifics

- App picking: **OpenAI** when `.env` has a key, else a strict **keyword parser**;
  exactly the apps asked for (no companion apps); **CRM only when
  leads/pipeline are mentioned**; website-first; `app_website` default.
- **Page detection**: OpenAI (`PAGE_LIST_SYSTEM`) + local fallback; `pages[]`
  and `page_count`.
- **Content + images**: `SITE_SYSTEM`, per-page `PAGES_SYSTEM`; OpenAI image
  API (`OPENAI_IMAGES=0` disables); JPEG compression before storage.
- **Standalone** (`new`, website-only apps): pure static site; registered in
  `data/standalone/`; served at `/site/<dbname>/`; `Edit with AI` widget
  injected at serve time; `site.json` keeps full page list + images.
- **Full-site edit**: `EDIT_SYSTEM`; `POST /site/<dbname>/ai-edit` returns a
  complete updated site; omitted pages are not re-added; `site.json` persisted.

### Live support chat

- **Widget**: `static/src/js/live_support.js` — a self-contained shadow-DOM
  Odoo-style chat button/window (header *Odoo Support*, greeting, quick
  replies, typing dots, composer, restart/close). Injected on every mirrored
  and custom page by `_inject_livechat_shim()`; no odoo.com requests.
- **Replies**: `POST /odoo_com_my/livechat/chat` (`controllers/livechat_ai.py`)
  sends the last 12 messages to **OpenAI** with an odoo.com-support system
  prompt; without a key or on failure, a friendly local fallback answers.
- **Persistence**: open/closed state, transcript and last-seen marker live in
  `localStorage` (`odoo_local_livechat_*`), so the toggle does not disappear
  and the conversation survives a reload.
- **Native embed disabled**: mirrored pages keep `can_load_livechat: false` and
  the old local `/im_livechat/assets_embed.js` injection was removed — it
  registered duplicate Owl services (`bottom_sheet`) and removed the button.
  The native `/im_livechat/support/1` page still works on its own.

## Requirements

- **Windows 10/11**
- **Python 3.12** (with `python.exe` on `PATH`)
- **PostgreSQL 16** (Windows installer; binaries commonly under
  `C:\Program Files\PostgreSQL\16\bin` or `C:\pg16fresh\pgsql\bin`)
- **Git**
- **Odoo 20** vendored under `vendor/odoo` (see `start-backend.cmd`)
- *(Optional)* **pgAdmin 4** as a standalone PostgreSQL admin tool

## Quick start

### First-time setup

```bat
start-backend.cmd
```

This clones Odoo into `vendor\`, creates `.venv`, and installs dependencies.

Then restore the database (from the `odoo-for-your-pc` bundle):

```bat
..\odoo-for-your-pc\restore.cmd
```

or place `odoo.dump` + `filestore.tar.gz` in `local-db\` and run
`db-dumps\restore-all.cmd`.

### Start PostgreSQL (if not running)

```powershell
C:\pg16fresh\pgsql\bin\pg_ctl.exe start -D C:\pgmain -o "-p 5432" -w -t 60
```

Use `psql.exe`, `PGPASSWORD=1234`, user `odoo`, port `5432` for manual DB work.

## Daily start

Double-click **`RUN_ALL.ps1`** (or `RUN_ALL.cmd`) — it starts PostgreSQL if
needed, then the Odoo sites. Or run a single site:

```bat
start-backend.cmd      :: main site -> http://127.0.0.1:8069/odoo
start-demo.cmd         :: demo site -> http://127.0.0.1:8070/odoo
```

Or manually:

```powershell
$wd = 'C:\Users\devops-ops\odoo-backend\odoo-app'
& "$wd\.venv\Scripts\python.exe" vendor\odoo\odoo-bin -c odoo.conf        # 8069
& "$wd\.venv\Scripts\python.exe" vendor\odoo\odoo-bin -c odoo-demo.conf   # 8070
```

**Only restart when code changes.** 8069 keeps `db_name = odoo`.

## Configuration

### `odoo.conf` (8069)

```ini
[options]
admin_passwd = admin
db_host = 127.0.0.1
db_port = 5432
db_user = odoo
db_password = 1234
db_name = odoo
dbfilter =
addons_path = vendor/odoo/addons,custom-addons
data_dir = data
http_interface = 127.0.0.1
http_port = 8069
list_db = True
workers = 0
db_maxconn = 90
```

### `odoo-demo.conf` (8070)

```ini
[options]
admin_passwd = admin
db_host = 127.0.0.1
db_port = 5432
db_user = odoo
db_password = 1234
dbfilter = ^.*$
server_wide_modules = base,web,local_demo
addons_path = vendor/odoo/addons,vendor/design-themes,custom-addons
data_dir = data
http_interface = 127.0.0.1
http_port = 8070
smtp_server = 127.0.0.1
smtp_port = 1025
list_db = True
workers = 0
db_maxconn = 16
```

### `.env` (secrets, not committed)

Created at `odoo-app/.env`. **Nothing is hardcoded in source.** Keys are read
at runtime from this file and re-read on every request (no restart needed):

```ini
OPENAI_API_KEY=<your-openai-key>      # empty -> offline local parser
OPENAI_MODEL=gpt-6-sol                # optional; default falls back to gpt-4o-mini
OPENAI_IMAGES=1                       # set 0 to disable image generation (saves credits/disk)
```

- API key is **not** hardcoded in any `.py` file; never commit or share `.env`.
- Keep `.env` gitignored. Do not paste secrets into logs or READMEs.

## Users & credentials

| Role        | Login                                 | Password    |
|-------------|---------------------------------------|-------------|
| Odoo admin  | `admin` (and every trial DB / site)   | `admin`     |
| Odoo user   | `moiz@inoviotech.com`                 | `moiz1234.` |
| PostgreSQL  | `odoo`                                | `1234`      |

- 8069 homepage `admin_passwd = admin`.
- **Everything local; no odoo.com writes, no credits, no IAP.**

## AI Builder

Entry points:

- **8069 homepage** hero → **✨ Build with AI Builder** (also next to
  *Try it free / Start now* and *Meet an advisor*)
- **`http://127.0.0.1:8069/ai-builder`**
- **`http://127.0.0.1:8069/trial`** inline **AI Builder** button

Flow:

1. Describe your business in one line.
2. Choose **`new`** (standalone static site / fresh) or **`odoo`** (keep local
   Odoo template pages + add detected pages).
3. AI picks apps (strict, no extras; CRM only when leads/pipeline is implied),
   writes content, generates + compresses images, detects requested pages.
4. Build → site/database is created.
5. **Edit with AI** remains available after building; describe a change; the
   AI returns a complete updated site; pages/images persist in `site.json`.

Website-only `new` builds → standalone static site at `/site/<dbname>/`.
Any backend app (CRM, Inventory, Sales, HR, etc.) → Odoo DB clone path so the
app actually installs. `odoo` mode keeps template pages and appends detected
pages.

## Trial & standalone sites

### Trial databases (8070)

1. Open `http://127.0.0.1:8069/trial` **or** `/ai-builder`.
2. Pick apps (45 available) or let AI pick; submit.
3. Fresh DB created (trials cloned from `trial_template`; standalone needs no DB).
4. Manage all sites at `http://127.0.0.1:8069/my/databases`
   (**Connect / Delete**; standalone Connect → `http://127.0.0.1:8070/site/<dbname>/`;
   trials → `http://127.0.0.1:8070/demo/backend/<dbname>`).
5. Overview + expiry: `http://127.0.0.1:8070/demo/dbs`. Trials expire after TTL.

### Standalone static sites

- Stored in `data/standalone/<dbname>/` (`index.html`, `*.html`, `style.css`,
  `app.js`, `assets/img`, `site.json`).
- Served traversal-safe at `http://127.0.0.1:8070/site/<dbname>/`
  (pretty URLs, trailing-slash redirect, correct MIME; HTML gets `Edit with AI`
  injected at serve time).
- Registered in `data/trial_registry.json` (`kind="standalone"`); listed in
  `/my/databases`; `enter` / `status` / `drop` handled; cleanup deletes the
  static folder instead of dropping a PostgreSQL database.
- `POST /site/<dbname>/ai-edit` performs a full-site AI replace; returns
  `{"ok": true}` or `{"ok": false, "error": "..."}`; empty edits rejected.

## Keeping it 100% local

- No cloud writes to odoo.com; no odoo.com credits; no IAP.
- Cloud-billing modules (`iap`, `sms`, `partner_autocomplete`, ...) **not
  installed**; nothing phones home to `iap.odoo.com`.
- `api_proxy.py` in `odoo_com_my` answers odoo.com-style JSON-RPC **locally**
  (the cloud used to fail with *"You do not have enough credits to submit this
  request"*); Turnstile site key is blanked locally.
- Optional hardening: `127.0.0.1 iap.odoo.com` in the Windows `hosts` file.
- Outgoing mail goes to the local sink `127.0.0.1:1025`; nothing is sent.
- Trial/standalone artifacts are local; expired trials are cleaned up; images
  are compressed; DB filestores can be pruned after dropping databases.

## Project layout

```
custom-addons/    our modules (odoo_com_my, local_demo, x_enterprise_apps, local_custom, ...)
vendor/           Odoo 20 Community source + design themes (vendored)
data/             filestore, session store, standalone sites, trial registry
data/standalone/  generated static sites (HTML/CSS/JS + site.json + assets/img)
db-dumps/         restore scripts + dumps
local-db/         machine-specific PostgreSQL helpers (not in git)
odoo.conf         main site (8069, db: odoo)
odoo-demo.conf    demo/trial site (8070, dbfilter ^.*$, server_wide_modules base,web,local_demo)
odoopc.conf       optional third site (db: odoopc, 8081)
.env              OPENAI_API_KEY / OPENAI_MODEL / OPENAI_IMAGES (not committed)
```

### Key files

- `custom-addons/odoo_com_my/controllers/mirror.py` — odoo.com mirror; homepage
  **AI Builder** injection; trial handling.
- `custom-addons/odoo_com_my/controllers/ai_builder.py` — `/ai-builder`,
  app picking (45 apps, `_MAX_APPS = 12`), OpenAI + offline parser, page
  detection, `/ai-builder/suggest`, `/ai-builder/build`, inline button injection.
- `custom-addons/odoo_com_my/controllers/portal_mirror.py` — `/my/databases`
  merge + standalone Connect; trial registry.
- `custom-addons/local_demo/controllers/main.py` — trial DB build; standalone
  build; `_apply_site_edit`; `/site`, `/ai-edit`, `/demo/*`.
- `custom-addons/local_demo/controllers/standalone.py` — static site generator;
  `save_image`; `Edit with AI` widget; `inject_editor`; `site.json`.
- `custom-addons/local_demo/controllers/site_gen.py` — `SITE_SYSTEM`,
  `PAGES_SYSTEM`, `PAGE_LIST_SYSTEM`, `EDIT_SYSTEM`, `render_homepage`.
- `custom-addons/local_demo/models/trial_cleanup.py` — expiry; standalone folder
  deletion.

## Notable fixes

- **`odoo-demo.conf` dbfilter**: without it, Odoo 20's `list_dbs()` only
  exposes `db_name`, blinding the trial builder; now `dbfilter = ^.*$` on 8070
  and `db_name = odoo` + no dbfilter on 8069.
- **8070 server-wide `local_demo`**: `/demo/*` and `/site/*` work with no bound DB.
- **`/demo/drop`**: `DROP DATABASE` can't run inside Odoo's transaction; uses a
  raw autocommit connection; PG16 `pg_terminate_backend(pid::int, 0)`.
- **Edit-with-AI page removal**: old pages are only used when AI omits the page
  list; removed pages are not re-merged; `site.json` is authoritative.
- **Odoo 20 details**: `ir.attachment` needs `raw` bytes; `website.page.url` /
  `ir.ui.view.arch_db` are JSONB; `website.menu.url` is computed.
- **No-credit local AI**: cloud-billing modules disabled; IAP endpoints stubbed.

## Troubleshooting

| Symptom | Fix |
|---|---|
| 8069 homepage empty / errors | Ensure PostgreSQL is up; `db_name = odoo`; restart only after code changes. |
| 8070 trial DB not found | `dbfilter = ^.*$` on 8070; `server_wide_modules = base,web,local_demo`. |
| AI Builder offline | `.env` `OPENAI_API_KEY` empty/unreachable → local parser; `source` badge shows `local`. |
| No images | Check `OPENAI_IMAGES` not `0`, key set, network to `api.openai.com`; images JPEG-compressed. |
| Standalone not in `/my/databases` | Check `data/standalone/<dbname>/` + `data/trial_registry.json`; `kind="standalone"`. |
| `Edit with AI` missing | HTML responses only; CSS/JS not injected; empty edit rejected; check `/site/<dbname>/ai-edit`. |
| Live chat button missing | Check `/odoo_com_my/static/src/js/live_support.js` loads and `/odoo_com_my/livechat/chat` returns JSON; restart 8069 after Python changes. |
| Live chat replies generic | `.env` `OPENAI_API_KEY` empty/unreachable → local fallback; check `source` in the JSON response. |
| Windows quoting errors in shell | Prefer a temp `.py` script over inline `python -c` with complex quotes. |
| Low disk | Compress images; drop unused DBs; prune filestore; cleanup expired trials. |

## Security

- Secrets (`OPENAI_API_KEY`, DB passwords) live in `.env` / Odoo config, **never
  hardcoded in source**; `.env` is not committed; secrets are not printed in
  logs or docs.
- Standalone `/site/<dbname>/` is **traversal-safe**.
- `/site/<dbname>/ai-edit` validates non-empty input; malformed AI JSON rejected.
- Only **your own** key is used; nothing is sent anywhere except OpenAI when a
  key is configured; everything else stays local.
- Trial apps are sandboxed per database; enterprise apps are local placeholders.

---

*Project: Odoo for Your PC — Local odoo.com Replica (Odoo 20).*

# Odoo for Your PC — Local odoo.com Replica

A fully **local, offline** Odoo setup that mirrors how odoo.com works: a main
CRM site plus a demo/trial site where every visitor gets a fresh database on
its own `<domain>.localhost` subdomain — like `<domain>.odoo.com`, but
everything runs on your own machine. No cloud, no credits, no internet
needed after setup.

## What's inside

| Piece | Port | Purpose |
|---|---|---|
| Main site | `127.0.0.1:8069` | CRM + local clone of odoo.com (`/trial`, `/my/databases`, docs, apps pages) |
| Demo/trial site | `127.0.0.1:8070` | Trial builder: creates a fresh database per domain in ~10 s |
| Community PC site | `127.0.0.1:8081` | Extra instance (`odoopc.conf`) |
| PostgreSQL | `127.0.0.1:5432` | Database (role `odoo` / `1234`) |
| Mail sink | `127.0.0.1:1025` | Outgoing mail is captured locally, never sent |

Login on every site and every trial database: **admin / admin**.

Custom addons (in `custom-addons/`):

- `odoo_com_my` — local mirror of odoo.com (portal, trial page, app pages,
  docs). Its API proxy answers odoo.com-style JSON-RPC **locally** instead of
  forwarding to odoo.com (cloud answers used to fail with
  *"You do not have enough credits to submit this request"*).
- `local_demo` — trial builder (`/demo/go`, `/demo/enter`, `/demo/drop`,
  `/demo/dbs`). New trials are cloned from the `trial_template` database in
  seconds.
- `x_enterprise_apps` — local, simplified editions of enterprise-only apps
  (Helpdesk, Knowledge, Documents, Planning, Sign, Payroll, ...).
- `local_custom`, `local_demo` data hooks.

## Requirements

- Windows 10/11
- Python 3.12 (with "Add python.exe to PATH")
- PostgreSQL 16 (Windows installer from postgresql.org)
- Git

## First-time setup

```bat
start-backend.cmd      :: clones Odoo into vendor\, creates .venv, installs deps
```

Then restore the database (from the `odoo-for-your-pc` bundle):

```bat
..\odoo-for-your-pc\restore.cmd
```

or place `odoo.dump` + `filestore.tar.gz` in `local-db\` and use
`db-dumps\restore-all.cmd`.

## Daily start

Double-click **`RUN_ALL.ps1`** — it starts PostgreSQL (if needed), then all
three Odoo sites. Or run a single site:

```bat
start-backend.cmd      :: main site  -> http://127.0.0.1:8069/odoo
start-demo.cmd         :: demo site  -> http://127.0.0.1:8070/odoo
```

## Using the trial flow

1. Open `http://127.0.0.1:8069/trial`, pick apps, submit.
2. A fresh database is created on `http://<your-domain>.localhost:8070`
   (progress page, then the login page — trials log in with admin / admin).
3. Manage all trials at `http://127.0.0.1:8069/my/databases`
   (Connect / Delete per database).
4. Overview of every trial DB with expiry dates:
   `http://127.0.0.1:8070/demo/dbs`. Trials expire after a TTL, like odoo.com.

## AI Builder

`http://127.0.0.1:8069/ai-builder` (or the **AI Builder** button at the top
of the trial page): describe your business in one line — the AI picks the
matching apps out of the 45, extracts the company name, reserves a free
database domain and builds the trial automatically (demo data included).

Two brains, picked automatically:

- **OpenAI** — put your API key in `.env` (`OPENAI_API_KEY=sk-...`,
  optional `OPENAI_MODEL`, default `gpt-4o-mini`) and the prompt is
  understood by OpenAI. No restart needed; the file is re-read per request.
- **Local parser** — with no key (or no internet / API error) a built-in
  keyword parser does the same job fully offline. The page shows which one
  answered (`OpenAI` / `local AI` badge).

`.env` is gitignored — the key never gets committed.

## Keeping it 100% local

- Cloud-billing modules (`iap`, `sms`, `partner_autocomplete`, ...) are
  **not installed** — nothing phones home to `iap.odoo.com`.
- `api_proxy.py` in `odoo_com_my` stubs odoo.com's JSON-RPC API locally.
- For extra safety, `127.0.0.1 iap.odoo.com` is added to the Windows `hosts`
  file so no module can reach Odoo's IAP service.

## Notable fixes in this repo

- **`odoo-demo.conf` dbfilter**: without it, Odoo 20's `list_dbs()` only
  exposes `db_name`, so the trial builder couldn't see existing trial
  databases (spurious "database already exists", trials that never open).
  `dbfilter = ^(%d|odoo_demo)$` maps `<domain>.localhost` to its database
  and keeps `127.0.0.1:8070` on the shared `odoo_demo` DB.
- **`/demo/drop`**: `DROP DATABASE` can't run inside Odoo's transaction, so
  trial deletion silently failed; it now uses a raw autocommit connection.

## Layout

```
custom-addons/    our modules (odoo_com_my, local_demo, x_enterprise_apps, ...)
vendor/           Odoo 20 community source + design themes (vendored)
data/             filestore, session store, trial registry
db-dumps/         restore scripts + dumps
local-db/         machine-specific PG helpers (not in git)
odoo.conf         main site (db: odoo)
odoo-demo.conf    demo/trial site (db: odoo_demo + one DB per trial domain)
odoopc.conf       third site (db: odoopc)
```

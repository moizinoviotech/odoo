# Odoo.com Local Replica

A complete local clone of odoo.com: mirrored marketing pages, trial/SaaS
flow with per-trial databases and subdomains, 34 website themes, offline
asset cache, and local editions of the enterprise apps.

## Stack
- Odoo 20 (community) — 3 servers: mirror (8069), trial/SaaS (8070), backup (8081)
- PostgreSQL 16 — all data local
- Python 3.12 venv

## Setup (fresh machine)
1. Clone this repo.
2. Get Odoo source: `git clone --depth 1 --branch 20.0 https://github.com/odoo/odoo vendor/odoo`
3. Get themes: `git clone --depth 1 --branch 20.0 https://github.com/odoo/design-themes vendor/design-themes`
4. `python -m venv .venv && .venv/Scripts/pip install -r vendor/odoo/requirements.txt`
5. Install PostgreSQL 16, create role `odoo` (password 1234, superuser, createdb).
6. Start servers:
   - `.venv/Scripts/python vendor/odoo/odoo-bin -c odoo.conf`
   - `.venv/Scripts/python vendor/odoo/odoo-bin -c odoo-demo.conf`
7. Initialize databases, then: `bash script/sync_mirror.sh && bash script/warm_offline.sh`

## Layout
- `custom-addons/odoo_com_my` — odoo.com mirror (pages, trial widget, checkout, My Databases)
- `custom-addons/local_demo` — trial/SaaS server (per-trial DBs, configurator flow, Connect)
- `custom-addons/x_enterprise_apps` — local editions of the 18 enterprise-only apps
- `db-schema/` — SQL schema dumps of the main databases
- `script/` — sync_mirror.sh (refresh pages), warm_offline.sh (cache assets)

import json
import logging
import os
from datetime import datetime, timedelta

import odoo
import odoo.modules.db
from odoo import models
from odoo.tools import config

_logger = logging.getLogger(__name__)

# odoo.com trials expire after 15 days; the local trials do the same.
TRIAL_TTL_DAYS = 15
LEGACY_DB = "odoo_demo"
_REGISTRY_FILE = "trial_registry.json"


def _registry_path():
    return os.path.join(config["data_dir"], _REGISTRY_FILE)


def _load_registry():
    try:
        with open(_registry_path(), encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_registry(data):
    with open(_registry_path(), "w") as f:
        json.dump(data, f)


def record_trial_creation(dbname, email="", apps="", enter_key="", kind="odoo"):
    """Remember when a trial database was created (and by whom), for the
    expiry cron, the taken-domain check and the My Databases page. Older
    entries hold just the creation timestamp as a string; all shapes are
    read back fine.

    kind is 'odoo' for a real database trial, or 'standalone' for a static
    site generated without any Odoo database behind it.

    enter_key is a one-time secret handed to whoever just created the
    trial: /demo/enter with a matching key opens the database without
    asking for the password (odoo.com auto-enters the trial creator);
    everyone else gets the login page."""
    data = _load_registry()
    data[dbname] = {
        "created": datetime.utcnow().isoformat(),
        "email": (email or "").strip().lower(),
        "apps": apps or "",
        "enter_key": enter_key or "",
        "kind": kind or "odoo",
    }
    _save_registry(data)


def update_trial_enter_key(dbname, enter_key):
    """Rotate (or set) a trial's one-time enter key without touching the
    creation timestamp."""
    data = _load_registry()
    entry = data.get(dbname)
    if isinstance(entry, dict):
        entry["enter_key"] = enter_key
        _save_registry(data)


def registry_entry(dbname):
    """Return (creation_iso_or_None, email_or_empty, apps_or_empty,
    enter_key_or_empty) for a trial database."""
    raw = _load_registry().get(dbname)
    if isinstance(raw, dict):
        return (
            raw.get("created", ""),
            (raw.get("email") or ""),
            (raw.get("apps") or ""),
            (raw.get("enter_key") or ""),
        )
    return raw or "", "", "", ""


class LocalDemoTrial(models.AbstractModel):
    _name = "local_demo.trial"
    _description = "Local trial database housekeeping"

    def _cron_drop_expired_trials(self):
        """Drop trial databases older than TRIAL_TTL_DAYS, like odoo.com
        removes expired trials. Only the main demo database runs this."""
        if self.env.cr.dbname != LEGACY_DB:
            return
        data = _load_registry()
        if not data:
            return
        existing = set(odoo.modules.db.list_dbs(force=True))
        cutoff = datetime.utcnow() - timedelta(days=TRIAL_TTL_DAYS)
        changed = False
        for dbname, entry in list(data.items()):
            standalone = isinstance(entry, dict) and entry.get("kind") == "standalone"
            site = os.path.join(config["data_dir"], "standalone", dbname)
            if standalone:
                # Static trial: only its folder on disk represents it.
                if not os.path.isfile(os.path.join(site, "index.html")):
                    del data[dbname]
                    changed = True
                    continue
            elif dbname not in existing:
                del data[dbname]
                changed = True
                continue
            created = entry.get("created", "") if isinstance(entry, dict) else entry
            try:
                created_dt = datetime.fromisoformat(created)
            except (TypeError, ValueError):
                continue
            if created_dt >= cutoff:
                continue
            _logger.info("local_demo: dropping expired trial %s", dbname)
            try:
                if standalone:
                    import shutil

                    shutil.rmtree(site, ignore_errors=True)
                else:
                    odoo.modules.db.drop(dbname)
            except Exception:
                _logger.exception("local_demo: failed to drop %s", dbname)
            del data[dbname]
            changed = True
        if changed:
            _save_registry(data)

#!/bin/bash
# sync_mirror.sh - Refresh the local odoo.com mirror cache.
# Clears the cached pages and re-fetches the key pages from odoo.com,
# so the local mirror (port 8069) serves current content.
#
# Usage:
#   ./script/sync_mirror.sh           # full sync (clear cache + warm pages)
#   ./script/sync_mirror.sh --soft    # warm only, keep existing cache
set -u
cd "$(dirname "$0")/.."

CACHE="custom-addons/odoo_com_my/data/mirror_cache"
BASE="http://127.0.0.1:8069"
PAGES="/ /pricing /trial /contactus /download /aboutus /upgrade /blog /forum /slides /jobs /events /customers /privacy /security /industries /partners /help /terms /legal /gdpr /trust-center /book /shop /app/website /app/crm /app/sales /app/invoicing /app/accounting /app/inventory /app/purchase /app/project /app/point-of-sale /app/manufacturing /app/ecommerce /app/email-marketing /app/sms-marketing /app/survey /app/blog /app/forum /app/events /app/elearning /app/expenses /app/fleet /app/live-chat /app/discuss /app/documents /web/login /web/signup"

echo "== mirror sync =="
curl -s -o /dev/null -w "mirror status: %{http_code}\n" --max-time 15 "$BASE/trial" || { echo "ERROR: mirror (8069) is not running. Start it first:"; echo "  .venv/Scripts/python vendor/odoo/odoo-bin -c odoo.conf"; exit 1; }

if [ "${1:-}" != "--soft" ]; then
  echo "clearing cache..."
  rm -rf "$CACHE"
fi

ok=0; fail=0
for p in $PAGES; do
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 90 "$BASE$p")
  if [ "$code" = "200" ]; then ok=$((ok+1)); else fail=$((fail+1)); echo "  WARN $code $p"; fi
done
echo "synced: $ok ok, $fail failed"

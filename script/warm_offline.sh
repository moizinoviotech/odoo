#!/bin/bash
# warm_offline.sh - Fetch every key page and every referenced asset through
# the local mirror so the whole site works with NO internet afterwards.
set -u
BASE="http://127.0.0.1:8069"
OUT=~/pptr/warm
mkdir -p "$OUT"
PAGES="/ /pricing /trial /contactus /download /aboutus /upgrade /blog /forum /slides /jobs /events /customers /privacy /security /industries /partners /help /terms /legal /gdpr /trust-center /shop /web/login /web/signup /app/website /app/crm /app/sales /app/invoicing /app/accounting /app/inventory /app/purchase /app/project /app/point-of-sale /app/manufacturing /app/ecommerce /app/email-marketing /app/sms-marketing /app/survey /app/blog /app/forum /app/events /app/elearning /app/expenses /app/fleet /app/live-chat /app/discuss /app/documents"

echo "== phase 1: pages =="
for p in $PAGES; do
  curl -s --max-time 90 "$BASE$p" -o "$OUT/page_$(echo "$p" | tr '/' '_').html"
done
echo "pages done"

echo "== phase 2: assets =="
grep -ho 'mirror-asset?u=[^"]\{10,220\}' "$OUT"/page_*.html | sort -u > "$OUT/assets.txt"
total=$(wc -l < "$OUT/assets.txt"); echo "$total unique assets"
n=0
while read -r A; do
  n=$((n+1))
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 120 "$BASE/$A")
  [ "$code" != "200" ] && echo "  WARN $code ${A:30:60}"
  [ $((n % 50)) = 0 ] && echo "  $n/$total..."
done < "$OUT/assets.txt"
echo "assets done: $n fetched"
ls ~/odoo-backend/odoo-app/custom-addons/odoo_com_my/data/asset_cache | wc -l

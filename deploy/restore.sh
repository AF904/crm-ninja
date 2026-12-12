#!/usr/bin/env bash
# Load a backup made on another CRM Ninja (e.g. your PC) into this server.
# Usage: bash ~/crm-ninja/deploy/restore.sh ~/crm-backup.json
set -euo pipefail
F="${1:-$HOME/crm-backup.json}"
[ -f "$F" ] || { echo "Can't find $F. Upload crm-backup.json first."; exit 1; }
cd "$HOME/crm-ninja"
DC="sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml"
$DC cp "$F" web:/tmp/crm-backup.json
$DC exec -T web python manage.py loaddata /tmp/crm-backup.json
$DC restart web worker
echo "Restored. Email account passwords must be typed again in Email → Accounts (they're encrypted with your PC's key)."

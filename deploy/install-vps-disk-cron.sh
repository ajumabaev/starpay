#!/usr/bin/env bash
# Daily disk maintenance — user crontab for GH Actions runner (shared VPS).
set -euo pipefail

ROOT="${1:-/opt/apps/starpay}"
SCRIPT="${ROOT}/deploy/vps-disk-maintenance.sh"
MARKER="starpay-disk-maintenance"

if [[ ! -f "$SCRIPT" ]]; then
  echo "missing ${SCRIPT}" >&2
  exit 1
fi
chmod 0755 "$SCRIPT"

CRON_LINE="20 4 * * * AGGRESSIVE=0 ${SCRIPT}"

LOG="${ROOT}/logs/disk-maintenance.log"
mkdir -p "${ROOT}/logs"
touch "$LOG"

TMP="$(mktemp)"
{
  crontab -l 2>/dev/null | grep -v "${MARKER}" | grep -v "starpay.*vps-disk-maintenance" || true
  echo "${CRON_LINE} >> ${LOG} 2>&1 # ${MARKER}"
} >"$TMP"
crontab "$TMP"
rm -f "$TMP"

echo "Installed user crontab for $(whoami) (log ${LOG})"
echo "Test: ${SCRIPT}"
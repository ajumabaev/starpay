#!/usr/bin/env bash
# Scheduled VPS disk hygiene — safe: never removes in-use named volumes (postgres/redis/media).
set -uo pipefail

LOG_TAG="starpay-disk"
ts() { date -Is 2>/dev/null || date; }

log() { echo "[$(ts)] $*"; }

USE_PCT="$(df -P / | awk 'NR==2 {gsub(/%/,""); print $5}')"
USE_PCT="${USE_PCT:-0}"
log "${LOG_TAG} start use=${USE_PCT}%"
log "${LOG_TAG} before: $(df -h / | awk 'NR==2 {print $3"/"$2" used "$5}')"

find /var/lib/docker/containers -name '*-json.log' -size +5M 2>/dev/null \
  | while read -r f; do
      log "${LOG_TAG} truncate ${f}"
      truncate -s 2M "$f" 2>/dev/null || true
    done

if command -v journalctl >/dev/null 2>&1; then
  journalctl --vacuum-size=100M >/dev/null 2>&1 || true
fi
apt-get clean >/dev/null 2>&1 || true

DOW="$(date +%u)"
if [[ "${USE_PCT}" -ge 70 ]] || [[ "${DOW}" -eq 7 ]] || [[ "${AGGRESSIVE:-0}" == 1 ]]; then
  log "${LOG_TAG} docker prune (use=${USE_PCT}% dow=${DOW} aggressive=${AGGRESSIVE:-0})"
  docker container prune -f >/dev/null 2>&1 || true
  docker image prune -af >/dev/null 2>&1 || true
  docker builder prune -af >/dev/null 2>&1 || true
  docker network prune -f >/dev/null 2>&1 || true
fi

USE_AFTER="$(df -P / | awk 'NR==2 {gsub(/%/,""); print $5}')"
log "${LOG_TAG} after use=${USE_AFTER}% $(df -h / | awk 'NR==2 {print $4" free"}')"
log "${LOG_TAG} done"
#!/usr/bin/env bash
# GHCR pulls from self-hosted VPS often hit transient net/http timeouts.
# Usage: source this file, then docker_pull_retry "ghcr.io/...:tag" [max_attempts]
set -euo pipefail

docker_pull_retry() {
  local image="$1"
  local max_attempts="${2:-6}"
  local attempt=1
  local wait_sec=15

  while [ "$attempt" -le "$max_attempts" ]; do
    echo "[docker-pull-retry] attempt ${attempt}/${max_attempts}: ${image}"
    if docker pull "$image"; then
      echo "[docker-pull-retry] ok: ${image}"
      return 0
    fi
    local code=$?
    if [ "$attempt" -ge "$max_attempts" ]; then
      echo "[docker-pull-retry] failed after ${max_attempts} attempts (exit ${code}): ${image}" >&2
      return "$code"
    fi
    echo "[docker-pull-retry] failed, waiting ${wait_sec}s before retry..."
    sleep "$wait_sec"
    if [ "$wait_sec" -lt 90 ]; then
      wait_sec=$((wait_sec + 15))
    fi
    attempt=$((attempt + 1))
  done
  return 1
}
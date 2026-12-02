#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
AGGRESSIVE=1 exec bash "${DIR}/vps-disk-maintenance.sh"
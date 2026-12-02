#!/bin/bash
# Install a GitHub Actions self-hosted runner for ajumabaev/starpay (shared VPS).
set -euo pipefail
TOKEN="${1:?registration token required}"
RUNNER_DIR=/opt/actions-runner-starpay
USER_NAME=actions

if ! id "$USER_NAME" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir /home/actions --shell /bin/bash "$USER_NAME"
fi
usermod -aG docker "$USER_NAME" || true

mkdir -p "$RUNNER_DIR"
if [[ ! -f "$RUNNER_DIR/config.sh" ]]; then
  curl -fsSL -o /tmp/actions-runner-linux-x64-2.329.0.tar.gz \
    https://github.com/actions/runner/releases/download/v2.329.0/actions-runner-linux-x64-2.329.0.tar.gz
  tar xzf /tmp/actions-runner-linux-x64-2.329.0.tar.gz -C "$RUNNER_DIR"
  rm -f /tmp/actions-runner-linux-x64-2.329.0.tar.gz
fi
chown -R "$USER_NAME:$USER_NAME" "$RUNNER_DIR"

if [[ -f "$RUNNER_DIR/.runner" ]]; then
  su -s /bin/bash "$USER_NAME" -c "cd '$RUNNER_DIR' && ./svc.sh stop" 2>/dev/null || true
fi

su -s /bin/bash "$USER_NAME" -c "cd '$RUNNER_DIR' && ./config.sh --url https://github.com/ajumabaev/starpay --token '$TOKEN' --name starpay-vps --labels vps,self-hosted --work _work --unattended --replace"

cd "$RUNNER_DIR"
./svc.sh install "$USER_NAME"
./svc.sh start
./svc.sh status
echo RUNNER_STARPAY_OK
# StarPay VPS (shared with ds-store)

Host: `86.107.197.220`. App path: `/opt/apps/starpay`. Domain: `market.jumabaev.com`.

Edge proxy: `/opt/caddy-proxy` (`deploy/caddy-proxy/sites/starpay.caddy` → `starpay-caddy:80`). Docker network: `web-proxy`.

## One-time bootstrap (root SSH)

```bash
mkdir -p /opt/apps/starpay
chown -R actions:actions /opt/apps/starpay
# First deploy rsyncs compose from GitHub Actions; or copy manually:
bash /opt/apps/starpay/deploy/gen-prod-env.sh
install -m 0644 /opt/apps/starpay/deploy/caddy-proxy/sites/starpay.caddy /opt/caddy-proxy/sites/starpay.caddy
docker restart caddy-proxy
```

GitHub **Environment `production`**:

| Name | Type | Value |
|------|------|--------|
| `PUBLIC_ORIGIN` | variable | `https://market.jumabaev.com` |
| `VPS_APP_PATH` | secret (optional) | `/opt/apps/starpay` |

Self-hosted runner (once):

```bash
# GitHub → starpay → Settings → Actions → Runners → New → copy token
sudo bash deploy/setup-runner-starpay.sh REGISTRATION_TOKEN
```

SSH from home: `deploy/allow-ssh-from-here.ps1` or **Actions → VPS ops** → `allow_ssh_ip`.

## CI/CD

Push `main` → CI (tests + docker-smoke) → **Deploy** workflow: GHCR build on `ubuntu-latest`, pull + `scripts/vps-deploy.sh` on runner `[self-hosted, vps]`.

Manual: **Actions → Deploy** (workflow_dispatch).
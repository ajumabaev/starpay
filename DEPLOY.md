# StarPay — Deploy Runbook

Single-host Docker Compose: **starpay-caddy** (HTTP) → frontend + backend + bot + Celery + Postgres + Redis + HUMO monitor.

On the shared VPS, TLS terminates at **caddy-proxy**; this stack joins `web-proxy` as `starpay-caddy`.

---

## Prerequisites

- Docker Engine + Compose v2
- Node.js 22+ (local scripts / first-time verify)
- Domain pointed at the VPS (production)
- GitHub repo + Actions secrets (for CI deploy)

---

## First-time VPS setup

```bash
git clone <repo> ~/starpay   # or /opt/starpay
cd ~/starpay
cp .env.example .env
# Edit secrets + PUBLIC_ORIGIN=https://your-domain
# Generate strong SECRET_KEY / FERNET_KEY / INTERNAL_SERVICE_TOKEN / DB/Redis passwords
# Set TONAPI_KEY from https://tonconsole.com (required for GRAM/TON wallet balances)
# Set DJANGO_ADMIN_URL_PATH to a non-default path (e.g. admin-x7k2m9)
npm run verify:env:prod
docker network create web-proxy   # once per VPS, if missing
docker network create admin_net   # shared with Console, once per VPS
npm run up:proxy                  # prod + proxy overlay (no host :80)
npm run createsuperuser
```

### Behind central caddy-proxy (required on shared VPS)

| Item | Value |
|------|--------|
| Docker network | `web-proxy` (external) + project `default` (backend/frontend) |
| Container name | `starpay-caddy` |
| App Caddy listen | HTTP `:80` only |
| Compose | `docker-compose.yml` + `.prod.yml` + `.proxy.yml` |
| TLS | Terminated by `/opt/caddy-proxy` |

`starpay-caddy` must be on **both** networks. If you only attach `web-proxy`, edge TLS works but you get **HTTP 502** (`lookup backend … server misbehaving`).

**Parent Caddyfile** (`/opt/caddy-proxy`):

```caddyfile
{$STARPAY_DOMAIN} {
	import common_proxy starpay-caddy
}
```

Set `STARPAY_DOMAIN` in caddy-proxy `.env`, then:

```bash
cd /opt/caddy-proxy && docker compose up -d
```

VPS `.env` for this app:

```bash
ENVIRONMENT=production
PUBLIC_ORIGIN=https://<STARPAY_DOMAIN>
CADDY_SITE_ADDRESS=:80
```

---

## CI/CD — GitHub → GHCR → VPS (same pattern as ds-store)

Push to `main`: **CI** (tests + docker-smoke) → **Deploy** (build/push on `ubuntu-latest`, pull + `scripts/vps-deploy.sh` on self-hosted runner `vps`).

Manual redeploy: **Actions → Deploy**. Ops (SSH UFW, recover stack): **Actions → VPS ops**. See [deploy/VPS.md](deploy/VPS.md).

### GitHub Environment `production`

| Name | Type | Required | Purpose |
|------|------|----------|---------|
| `PUBLIC_ORIGIN` | variable (or secret) | recommended | `https://market.jumabaev.com` — baked into frontend image SEO |
| `VPS_APP_PATH` | secret | no | Default `/opt/apps/starpay` |

Deploy does **not** use inbound SSH from GitHub-hosted runners. A self-hosted runner on the VPS (`deploy/setup-runner-starpay.sh`) or the existing `ds-store-vps` runner (label `vps`) runs the deploy job.

## GHCR on the VPS

Packages are private. Deploy logs in with `GITHUB_TOKEN` on the runner. Manual pull needs a PAT with `read:packages`:

```bash
echo YOUR_PAT | docker login ghcr.io -u ajumabaev --password-stdin
```

### Image contract

Compose uses:

- `${STARPAY_BACKEND_IMAGE:-starpay-backend:local}`
- `${STARPAY_FRONTEND_IMAGE:-starpay-frontend:local}`
- `${STARPAY_BOT_IMAGE:-starpay-bot:local}`

Deploy writes `deploy/images.env` (see `deploy/images.env.example`), including
`STATIC_ASSET_VERSION`.

Manual restart:

```bash
bash scripts/vps-deploy.sh
# or: VPS_DEPLOY_SKIP_PULL=1 bash scripts/vps-deploy.sh
```

---

## Post-deploy admin checklist

1. App config → bot token, enable bot (starts `bot` profile container)
2. Payment cards → receiving HUMO/Uzcard number(s)
3. Account (Telethon) → authorize for `@HUMOcardbot` scrape (`humo_monitor` waits until auth)
4. Fiat rates / buy margin
5. Fund **USDT** on MEXC spot (same account as API keys)
6. Keep `swap_execution_enabled` **OFF** until MEXC keys + USDT + withdraw are verified
7. Turn kill-switch **ON** only when ready for live GRAMUSDT buy + GRAM withdraw
8. Smoke: open WebApp → quote → create order (fulfill only after kill-switch ON)

### Ops notes

- Backend starts with `migrate --noinput` only — commit migrations in git; never rely on runtime `makemigrations` in prod
- Dev overlay (`npm run up:dev`) still runs `makemigrations`
- Media uploads are served by Django at `/media/` (Caddy proxies them). With Cloudflare R2 enabled (`USE_R2_MEDIA`), library/gift/avatar bytes live in the public bucket and browsers use `https://media.market.jumabaev.com/…` — see [deploy/R2.md](deploy/R2.md). Prefer bucket lifecycle/versioning over relying only on tarball `backend/media` when R2 is on.
- Rotate MEXC keys if they ever leaked into chat/logs; whitelist VPS egress IP on MEXC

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

## CI/CD — GitHub → GHCR → VPS

Push to `main` runs CI, then builds/pushes images and deploys. Manual: Actions → Deploy.

### GitHub secrets / variables (environment `production`)

| Name | Type | Required | Purpose |
|------|------|----------|---------|
| `VPS_HOST` | secret | yes (for deploy) | VPS hostname/IP |
| `VPS_USER` | secret | yes (for deploy) | SSH user |
| `SSH_PRIVATE_KEY` | secret | yes (for deploy) | Private key for GitHub Actions → VPS |
| `VPS_APP_PATH` | secret | no | App dir on VPS; default `~/starpay` |
| `PUBLIC_ORIGIN` | **variable** (or secret) | no | Baked into frontend image for SEO only. Runtime always uses VPS `.env`. |

Image **build** does not SSH to the VPS. Deploy SSHs in, logs into GHCR with `GITHUB_TOKEN`, **`docker pull`s on the VPS**, then `compose up`. (We do not pipe `docker save` over SSH — that often hangs with no logs.)

## GHCR on the VPS

Packages are private. CI logs in with `GITHUB_TOKEN` during deploy. Manual `docker pull` /
`compose up` without `--pull never` needs a PAT:

```bash
# GitHub → Settings → Developer settings → PAT (classic) with read:packages
echo YOUR_PAT | docker login ghcr.io -u ajumabaev --password-stdin
```

Or avoid registry entirely when the image is already on the host:

```bash
docker compose ... up -d --force-recreate --pull never backend
docker images | grep starpay-bot
docker tag ghcr.io/ajumabaev/starpay-bot:<sha> starpay-bot:local
```


### How to create `SSH_PRIVATE_KEY`

On your **local machine** (once):

```bash
# Dedicated deploy key (no passphrase — Actions cannot type one)
ssh-keygen -t ed25519 -C "starpay-github-deploy" -f ./starpay_deploy_ed25519 -N ""
```

On the **VPS**:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
# paste contents of starpay_deploy_ed25519.pub:
echo "ssh-ed25519 AAAA… starpay-github-deploy" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

In **GitHub → Settings → Environments → production → Secrets**:

- `SSH_PRIVATE_KEY` = full contents of `starpay_deploy_ed25519` (the **private** file, including `-----BEGIN … KEY-----` lines)
- `VPS_HOST` = `1.2.3.4` or `vps.example.com`
- `VPS_USER` = e.g. `root` or `ubuntu`

Then delete the local private key file after uploading (or store it in a password manager). Do **not** commit it to the repo.

Test from your PC:

```bash
ssh -i ./starpay_deploy_ed25519 -o IdentitiesOnly=yes $VPS_USER@$VPS_HOST "echo ok"
```

Optional: set Environment **Variable** `PUBLIC_ORIGIN=https://your-domain` so the frontend image has correct SEO metadata (not required for the app to work).

If deploy later fails with `Permission denied (publickey)`:

1. Secret must be the **private** file (`starpay_deploy_ed25519`), not `.pub`
2. Matching `.pub` line must be in VPS `~/.ssh/authorized_keys` for `VPS_USER`
3. Paste the whole key including `BEGIN`/`END` lines; no extra quotes
4. Test: `ssh -i ./starpay_deploy_ed25519 -o IdentitiesOnly=yes $VPS_USER@$VPS_HOST "echo ok"`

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
- Media uploads are served by Django at `/media/` (Caddy proxies them)
- Rotate MEXC keys if they ever leaked into chat/logs; whitelist VPS egress IP on MEXC

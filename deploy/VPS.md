# StarPay VPS (shared with ds-store)

Host: `86.107.197.220`. App path: `/opt/apps/starpay`. Domain: `starpay.com.uz`.

Edge proxy: `/opt/caddy-proxy` (`deploy/caddy-proxy/sites/starpay.caddy` → `starpay-caddy:80`). Docker network: `web-proxy`.

## Cloudflare (zone `jumabaev.com`)

- `A` `market` (and `www.market` if used) → `86.107.197.220`, **proxied** (orange cloud).
- **SSL/TLS → Overview: encryption mode `Full`** (not *Full (strict)*). Origin uses Caddy `tls internal`, like `ds-store.uz`.
- Error **526** with origin up → almost always *Full (strict)* on this zone while the origin serves Caddy internal CA.
- Alternative for strict: [Cloudflare Origin CA](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/) cert mounted on `/opt/caddy-proxy`.

## One-time bootstrap (root SSH)

```bash
mkdir -p /opt/apps/starpay
chown -R actions:actions /opt/apps/starpay
# First deploy rsyncs compose from GitHub Actions; or copy manually:
bash /opt/apps/starpay/deploy/gen-prod-env.sh
install -m 0644 /opt/apps/starpay/deploy/caddy-proxy/sites/starpay.caddy /opt/caddy-proxy/sites/starpay.caddy
install -m 0644 /opt/apps/starpay/deploy/caddy-proxy/sites/market.caddy /opt/caddy-proxy/sites/market.caddy
docker restart caddy-proxy
```

GitHub **Environment `production`**:

| Name | Type | Value |
|------|------|--------|
| `PUBLIC_ORIGIN` | variable | `https://starpay.com.uz` (no locale segment) |

`WEBAPP_ENTRY_URL` defaults to `{PUBLIC_ORIGIN}/en/shop` — only the **bot Menu / Web App entry** default. User locale still comes from DB + cookies (`/me` after login); Mini App and browser redirect `/en/…` → `/ru/…` when profile says `ru`. BotFather Login Widget domain = `starpay.com.uz` (no path).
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

## Cloudflare R2 (`.env` на VPS)

1. R2 token с доступом к **обоим** `starpay-store-*-prod` (не `storebox-*`).
2. На сервере: `bash deploy/configure-r2-env.sh` → дописать ключи в `.env` → `bash scripts/vps-deploy.sh`.
3. GitHub **Variables**: `NEXT_PUBLIC_MEDIA_CDN_HOST=media.starpay.com.uz` и пересборка frontend (Deploy).
4. Подробно: [deploy/R2.md](R2.md).

## Fragment on production VPS

Cloudflare often returns **403** to datacenter IPs. StarPay stays on **`fragment-api-py==8.1.0`** (code uses `FragmentAPI` 8.x). Do **not** bump to 14.x without a migration — API renamed (`FragmentClient` async, cookies required, etc.). **Never** install `fragment-api-py==14.4.2` (compromised PyPI release).

**Required on VPS `.env`:**

```bash
DATAIMPULSE_LOGIN=...
DATAIMPULSE_PASSWORD=...   # each $ → $$ in .env for Compose
TONAPI_KEY=...             # tonconsole.com — wallet balances
FRAGMENT_PROXY_ENABLED=1   # optional if login+password set (auto-enables proxy)
```

Then in Django admin → **Wallet**: treasury mnemonic, Fragment phone login, complete Fragment auth (cookies). Restart after `.env` change:

```bash
cd /opt/apps/starpay && docker compose ... restart backend celery_worker celery_beat
```

Logs should show `fragment_curl_cffi_http ... mode=proxy`, not only `mode=direct`. Quick check from VPS: `curl -sI -o /dev/null -w '%{http_code}' https://fragment.com/` → often **403** direct (expected).

## Memory

Prod overlay (`docker-compose.prod.yml`) caps the StarPay stack ≈ **3.0G** (db 512, redis 192, backend 768, celery worker 512+beat 128, humo_monitor 192, bot 128, frontend 512, app-caddy 96) on a **4G** VPS with ds-store stopped — leaves room for OS, `caddy-proxy`, and the GitHub runner.

## User avatars (R2 / Telethon)

Fragment `searchStarsRecipient` often returns `data:image/svg+xml` (initials only). App avatars use **Bot API → Telethon `@username` → Fragment https**, then `persist_profile_photo` → R2 when `USE_R2_MEDIA`.

After deploy, retry failed users:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend \
  python manage.py sync_user_profile_photos --only-missing --clear-telethon-cache --verbose --limit 50
```

Full batch (excludes support/test handles in script):

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T backend \
  python manage.py shell < scripts/vps_batch_fragment_r2_avatars.py
```

Optional: clear stale **recipient** photo negatives only if gift proxy photos break: Redis keys `recipient_photo_v2:*` (separate from app-user `core:app_user_profile_photo:v1:*`).
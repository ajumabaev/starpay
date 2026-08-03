# Bitz

Telegram WebApp crypto marketplace — buy crypto (GRAM, ex-Toncoin) for fiat. Platform holds USDT on [MEXC](https://www.mexc.com) spot; on fulfillment it market-buys GRAMUSDT and withdraws GRAM to the user's address.

## Stack

- Backend: Django + Django Ninja + Celery + Redis + Postgres
- Bot: aiogram (token/webapp URL from admin panel)
- Frontend: Next.js + Tailwind CSS (same-origin `/api`)
- Infra: Docker Compose + Caddy
- Exchange: MEXC Spot REST (`/api/v3` book ticker, orders, capital withdraw)

## Env contract

Only secrets + `PUBLIC_ORIGIN` live in `.env`.
`ALLOWED_HOSTS`, `REDIS_URL`, DB host/port, `DEBUG`, API URL are derived automatically.
Bot token, fiat rates, buy margin, execution kill-switch, mock payment flags — admin panel.
MEXC API keys live in `.env` (`MEXC_API_KEY`, `MEXC_API_SECRET`).

## Quick start

1. `npm run setup:env`
2. Fill `.env` (`PUBLIC_ORIGIN`, secrets)
3. Development: `npm run up:dev`
4. Create admin user: `npm run createsuperuser`
5. Production-like: `npm run up`
6. Behind main VPS Caddy: `npm run up:proxy`
7. Open admin → App config → set bot token, enable bot; fund USDT on MEXC spot
8. Smoke: `npm run smoke`

### Frontend-only design mode

No Docker / backend / Telegram — mock API + hot reload:

```bash
cd frontend && npm install   # once
npm run dev:ui               # from repo root → http://localhost:3000
```

Seeded mock routes: home, orders tabs, `/orders/design-pending/success`, `/orders/design-pending/pay`.

- Site: `PUBLIC_ORIGIN`
- API: `PUBLIC_ORIGIN/api`
- Admin: `PUBLIC_ORIGIN/<DJANGO_ADMIN_URL_PATH>/`
- Health: `PUBLIC_ORIGIN/api/health/`

## MVP scope

- Bottom nav: **Home**, **Orders**
- Buyable asset: **GRAM** only (multi-asset schema ready)
- Fiat payment: **HUMO/Uzcard exact-amount** (Telegram scrape of `@HUMOcardbot`, pattern from premium-service)
  - `amount_to_pay = ceil(UZS) + payment_id` where `payment_id ∈ [1, 99]`
  - UI: Home → success → **Pay** (card + exact amount); Orders also have **Pay**
- Inventory: platform holds **USDT** on MEXC spot; JIT market buy GRAMUSDT → withdraw GRAM to the user
- Ledger: fiat credit + USDT debit + `OnChainTransfer` rows linked to each order; `PaymentEvent` audits scrape matches

### Card payment ops

1. Admin → **Payment cards** — add receiving card(s)
2. Admin → App config — enable `card_payment_enabled`, set payment TTL
3. Admin → **Account** — Telethon auth for `@HUMOcardbot` (`humo_monitor` service waits until authorized)
4. Dev fallback: `payment_mock_enabled` + `POST /orders/{id}/pay/mock` (DEBUG only)

### Treasury (MEXC)

Fund **USDT** on the MEXC spot account tied to `MEXC_API_KEY`/`MEXC_API_SECRET` (key needs spot read + trade + withdraw, IP whitelist recommended; withdraw usually requires KYC).  
Keep `swap_execution_enabled` OFF (admin → Wallet) to block live fulfill; turn ON when ready for live MEXC buy + GRAM withdrawal.

See [DEPLOY.md](./DEPLOY.md) for VPS + GitHub Actions.
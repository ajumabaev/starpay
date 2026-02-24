# ⭐️ Premium Service: Telegram Stars Bot

A professional, production-ready Telegram bot for purchasing **Telegram Stars** using local P2P payments (UZS) and fulfilling orders via the **Fragment API**.

---

## 🚀 Features

### **For Users**
- **Instant Star Purchase**: Buy Telegram Stars (50 to 3000+) directly through the bot.
- **P2P Payments**: Support for local UZS card payments (Humo/Uzcard) with automated verification.
- **Multi-language Support**: Available in **English**, **Russian**, and **Uzbek**.
- **Order Tracking**: Real-time status updates and order history.
- **Subscription Lock**: Optional requirement for users to join specific channels before using the bot.

### **For Admins**
- **Dynamic Control Panel**: Manage all system parameters (prices, limits, technical work) directly from Telegram.
- **Financial Audit**: Real-time revenue statistics, volume tracking, and TON liquidity forecasting.
- **P2P Monitoring**: Background listener for Humo payments with unique price offset matching.
- **System Health**: Automated diagnostic suite (`/health`) checking Redis, Postgres, Fragment API, and TON Node.
- **Transaction Management**: Manually retry, refund, or cancel orders from the admin UI.

---

## 🛠 Tech Stack

- **Framework**: [Aiogram 3.x](https://github.com/aiogram/aiogram) (Asynchronous Telegram Bot API)
- **Database**: [PostgreSQL](https://www.postgresql.org/) with [SQLAlchemy 2.0](https://www.sqlalchemy.org/) (Async)
- **Caching & FSM**: [Redis](https://redis.io/)
- **P2P Listener**: [Pyrogram](https://github.com/pyrogram/pyrogram) (Userbot for payment notification scraping)
- **Blockchain**: [Tonutils](https://github.com/tonutils/tonutils) (Fragment API & TON interaction)
- **Deployment**: [Docker](https://www.docker.com/) & Docker Compose
- **Monitoring**: [Sentry](https://sentry.io/) for error tracking

---

## 📦 Installation

### **Prerequisites**
- Docker & Docker Compose
- Telegram Bot Token (from [@BotFather](https://t.me/BotFather))
- Telegram API ID/Hash (from [my.telegram.org](https://my.telegram.org))
- Fragment.com account with active session cookies

### **Setup**
1. **Clone the repository**:
   ```bash
   git clone https://github.com/yourusername/premium-service.git
   cd premium-service
   ```

2. **Configure Environment**:
   Copy the example environment file and fill in your secrets:
   ```bash
   cp .env.example .env
   ```

3. **Build and Launch**:
   ```bash
   docker-compose up -d --build
   ```

---

## ⚙️ Configuration Guide

Key variables in `.env`:
- `BOT_TOKEN`: Your main bot token.
- `ADMIN_IDS`: Comma-separated list of Telegram User IDs for admin access.
- `HUMO_SESSION_STRING`: Pyrogram session string for the P2P listener userbot.
- `FRAGMENT_COOKIES`: Raw cookies from Fragment.com (used for Star fulfillment).
- `SENTRY_DSN`: Optional Sentry URL for error monitoring.

---

## 🛡 Security & Resilience

- **Throttling Middleware**: Protects the bot from spam attacks.
- **Readiness Middleware**: Automatically switches the bot to maintenance mode if a critical dependency (like Database or Redis) fails.
- **Peer Warm-up**: The P2P listener uses an aggressive dialog cache to prevent Pyrogram's `Peer id invalid` crashes.
- **Encrypted Storage**: Sensitive configuration data is handled securely within the environment and database.

---

## 📊 Admin Commands

- `/config` — Main system configuration and deployment settings.
- `/health` — Full infrastructure integrity audit.
- `/stats` — Revenue metrics and performance reports.
- `/balance` — Liquidity management and TON forecasting.
- `/test` — Diagnostic suite for logic and calculations.

---

## 📝 License

Distributed under the **MIT License**. See `LICENSE` for more information.

---

## 🆘 Support

For any technical issues or deployment help, please contact [@asadbek09_08](https://t.me/asadbek09_08).

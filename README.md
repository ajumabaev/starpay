# Premium Telegram Star Service

A self-hosted service for automating Telegram Star purchases via Fragment and monitoring payments on TON blockchain.

## 🚀 Quick Start

### 📋 Prerequisites
- Docker & Docker Compose
- Telegram Bot Token ([@BotFather](https://t.me/BotFather))
- TON Wallet API Key

### 🛠️ Configuration

1. **Initialize Environments**:
   Copy the example environment files and fill in your secrets.
   ```bash
   cp .env.example .env
   cp backend/.env.example backend/.env
   cp frontend/.env.example frontend/.env
   ```

2. **Crucial Secrets**:
   - `BOT_TOKEN`: Your Telegram Bot token.
   - `REDIS_PASSWORD`: Secure string for Redis authentication.
   - `BROWSERLESS_TOKEN`: Long random hex for Chrome automation security.
   - `ENCRYPTED_FIELD_KEY`: Secure salt used for deriving the In-Memory Vault master key.

### 📦 Run with Docker

```bash
docker-compose up -d
```

The service will be available at:
- **Frontend**: `http://localhost`
- **API Docs**: `http://localhost/docs/`
- **Admin Panel**: `http://localhost/admin/`

## 🔄 CI/CD

The project includes a GitHub Actions pipeline (`.github/workflows/ci.yml`) that automatically:
- **Lints**: Runs `flake8` (backend) and `eslint` (frontend).
- **Tests**: Runs `pytest` suite for the Django backend.
- **Builds**: Verifies both the frontend production build and Docker container builds.

## 🏗️ Architecture

- **Frontend**: React (Vite) SPA
- **Backend**: Django (Ninja API) + Daphne (ASGI)
- **Database**: PostgreSQL 16
- **Task Queue**: In-process APScheduler (replaces Celery)
- **Automation**: Browserless (Chrome CDP) for Fragment scraping
- **Gateway**: Caddy with automatic TLS

## 🔒 Security

- **Sensitive Data**: Payment and account session data are encrypted in the database using an **Advanced Automated Vault** (AES-256-GCM + Argon2id).
- **Security Architecture**:
  - **Isolated Storage**: Keys (Master Secret & Encrypted DEK) are stored in `/vault/` within the container—completely isolated from the project code.
  - **Automated Startup**: The system automatically initializes and unlocks on boot (via Docker entrypoint) using a persistent `vault_secrets` volume.
  - **Hardware Binding**: Encryption is bound to the server's unique ID (Machine ID + Hostname).
  - **Migration**: To migrate from the legacy vault, run `docker compose exec backend python manage.py changevault --legacy`.
- **Infrastructure**: No secrets are stored in the application directory or committed to the repository; always use isolated volumes for keys.
- **Monitoring**: Automated payment monitoring runs in an isolated subprocess with file-based locking.

## 🛠️ Development

To update the backend code in real-time while running Docker:
1. Ensure the `backend` service volume mount is enabled in `docker-compose.yml`.
2. Backend code resides in `/backend/apps/`.

## 📜 License
This project is licensed under the MIT License - see the [LICENSE.md](LICENSE.md) file for details.

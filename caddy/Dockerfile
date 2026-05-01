# ── Stage 1: build React app ──────────────────────────────────────────────────
FROM node:20-alpine AS builder

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json* ./
# npm install updates lockfile if needed, then ci for reproducible install
RUN npm install && npm ci --prefer-offline

COPY frontend/ .

# In production, frontend and API are served on the same origin by Caddy,
# so VITE_API_URL is typically empty.
ARG VITE_API_URL=""
ENV VITE_API_URL=$VITE_API_URL

RUN npm run build

# ── Stage 2: Caddy serves SPA + reverse proxy ───────────────────────────────
FROM caddy:2.8-alpine

# Static SPA assets
COPY --from=builder /app/dist /srv

EXPOSE 80 443

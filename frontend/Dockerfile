# ── Stage 1: build React app ──────────────────────────────────────────────────
FROM node:20-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json* ./
# npm install updates the lock file if it's out of sync, then does a clean install
RUN npm install && npm ci --prefer-offline

COPY . .

# In production, frontend is served from the same domain as the API via nginx,
# so VITE_API_URL is empty — all /api/ requests go to the same origin.
ARG VITE_API_URL=""
ENV VITE_API_URL=$VITE_API_URL

RUN npm run build

# ── Stage 2: nginx serves the built SPA ───────────────────────────────────────
FROM nginx:1.27-alpine

# Copy built React bundle
COPY --from=builder /app/dist /usr/share/nginx/html

# Remove default nginx config; the real one is mounted at runtime via volume
RUN rm /etc/nginx/conf.d/default.conf

EXPOSE 80

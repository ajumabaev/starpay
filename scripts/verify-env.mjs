/**
 * Host-side .env preflight (before docker compose).
 *
 *   node scripts/verify-env.mjs
 *   node scripts/verify-env.mjs --prod
 *   node scripts/verify-env.mjs --strict
 *
 * Never prints secret values.
 */
import { existsSync } from "node:fs";
import {
  constructDatabaseUrl,
  constructRedisUrl,
  deriveFromPublicOrigin,
  envFile,
  fail,
  isInsecureForProduction,
  isPlaceholder,
  parseEnvFile,
  warn,
} from "./lib/env.mjs";

const args = new Set(process.argv.slice(2));
const prod = args.has("--prod");
const strict = args.has("--strict") || prod;

if (!existsSync(envFile)) {
  fail("Missing .env — run: npm run setup:env");
}

const env = parseEnvFile(envFile);
const required = ["PUBLIC_ORIGIN", "SECRET_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "FERNET_KEY", "INTERNAL_SERVICE_TOKEN"];

for (const key of required) {
  if (!(env[key] || "").trim()) {
    fail(`${key} is required in .env`);
  }
}

const environment = (env.ENVIRONMENT || "development").trim().toLowerCase();
if (!["development", "production"].includes(environment)) {
  fail("ENVIRONMENT must be development or production");
}

const derived = deriveFromPublicOrigin(env.PUBLIC_ORIGIN);
const redisUrl = constructRedisUrl(env.REDIS_PASSWORD);
const databaseUrl = constructDatabaseUrl({
  user: env.POSTGRES_USER,
  password: env.POSTGRES_PASSWORD,
  db: env.POSTGRES_DB,
});

function checkSecret(key) {
  const value = (env[key] || "").trim();
  if (prod || environment === "production") {
    if (isInsecureForProduction(value)) {
      fail(`${key} is too weak or a sample value — refused for production`);
    }
    return;
  }
  if (isPlaceholder(value)) {
    if (strict) fail(`${key} still uses a placeholder value`);
    warn(`${key} still looks like a placeholder (ok for local up:dev)`);
  }
}

checkSecret("SECRET_KEY");
checkSecret("FERNET_KEY");
checkSecret("INTERNAL_SERVICE_TOKEN");
checkSecret("POSTGRES_PASSWORD");
checkSecret("REDIS_PASSWORD");

if (prod || environment === "production") {
  if ((env.POSTGRES_PASSWORD || "").length < 12) fail("POSTGRES_PASSWORD is too weak for production");
  if ((env.REDIS_PASSWORD || "").length < 12) fail("REDIS_PASSWORD is too weak for production");
  if (!(env.MEXC_API_KEY || "").trim() || !(env.MEXC_API_SECRET || "").trim()) {
    fail("MEXC_API_KEY and MEXC_API_SECRET are required for production (spot read + trade + withdraw)");
  }
  if (adminPath === "admin") {
    warn("DJANGO_ADMIN_URL_PATH is still 'admin' — use a non-guessable path in production");
  }
}

const adminPath = (env.DJANGO_ADMIN_URL_PATH || "admin").trim().replace(/^\/+|\/+$/g, "");
if (!adminPath || adminPath.includes("/") || adminPath.startsWith(".")) {
  fail("DJANGO_ADMIN_URL_PATH must be a single URL path segment (e.g. admin or admin-x7k2)");
}

console.log("[env] ok");
console.log(`  ENVIRONMENT          ${environment}`);
console.log(`  PUBLIC_ORIGIN        ${derived.origin}`);
console.log(`  ALLOWED_HOSTS        ${derived.allowedHosts.join(",")}`);
console.log(`  API (browser)        ${derived.apiPublicPath}`);
console.log(`  ADMIN_URL            /${adminPath}/`);
console.log(`  DATABASE_URL         postgres://***@db:5432/${env.POSTGRES_DB}`);
console.log(`  REDIS_URL            redis://:***@redis:6379/0`);
console.log(`  DEBUG                ${environment !== "production"}`);
console.log(`  Bot token            admin panel (Fernet-encrypted at rest)`);
console.log(`  WebApp URL           PUBLIC_ORIGIN (.env)`);
console.log(`  MEXC_API_KEY         ${(env.MEXC_API_KEY || "").trim() ? "set" : "(empty — fulfillment disabled)"}`);
console.log(`  MEXC_API_SECRET      ${(env.MEXC_API_SECRET || "").trim() ? "set" : "(empty — fulfillment disabled)"}`);

// Expose derived values for compose wrapper if needed later.
process.env.BITZ_DERIVED_REDIS_URL = redisUrl;
process.env.BITZ_DERIVED_DATABASE_URL = databaseUrl;
process.env.BITZ_DERIVED_ALLOWED_HOSTS = derived.allowedHosts.join(",");

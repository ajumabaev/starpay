/**
 * Shared env helpers for setup/verify/compose scripts.
 */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
export const envFile = join(root, ".env");
export const envExample = join(root, ".env.example");

export function parseEnvFile(path = envFile) {
  if (!existsSync(path)) return {};
  const out = {};
  for (const line of readFileSync(path, "utf8").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const eq = trimmed.indexOf("=");
    if (eq <= 0) continue;
    const key = trimmed.slice(0, eq).trim();
    let val = trimmed.slice(eq + 1).trim();
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
      val = val.slice(1, -1);
    }
    out[key] = val;
  }
  return out;
}

export function fail(message) {
  console.error(`[env] ${message}`);
  process.exit(1);
}

export function warn(message) {
  console.warn(`[env] WARN ${message}`);
}

export function isPlaceholder(value) {
  const v = String(value || "").trim().toLowerCase();
  if (!v) return true;
  return (
    v.includes("change-me") ||
    v === "secret" ||
    v === "password" ||
    v === "admin123" ||
    v === "starpay"
  );
}

export function isInsecureForProduction(value) {
  const v = String(value || "").trim();
  return !v || v.length < 16 || isPlaceholder(v);
}

export function deriveFromPublicOrigin(originRaw) {
  const origin = String(originRaw || "").trim().replace(/\/$/, "");
  let hostname = "";
  try {
    const parsed = new URL(origin);
    if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname) {
      throw new Error("invalid");
    }
    hostname = parsed.hostname;
  } catch {
    fail(`PUBLIC_ORIGIN must be a full http(s) URL (got ${origin || "empty"})`);
  }
  return {
    origin,
    hostname,
    webappEntryUrl: `${origin}/en`,
    apiPublicPath: "/api",
    allowedHosts: Array.from(new Set(["127.0.0.1", "localhost", "backend", hostname])),
  };
}

export function constructRedisUrl(password) {
  const pwd = encodeURIComponent(String(password || ""));
  return `redis://:${pwd}@redis:6379/0`;
}

export function constructDatabaseUrl({ user, password, db }) {
  return `postgres://${encodeURIComponent(user)}:${encodeURIComponent(password)}@db:5432/${encodeURIComponent(db)}`;
}

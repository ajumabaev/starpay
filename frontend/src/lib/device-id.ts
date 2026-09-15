/** Stable device id for antifraud trail (Telegram Mini App). */

import { getAnalyticsSessionId } from "@/lib/analytics-session";

const STORAGE_KEY = "starpay_device_id";

function randomId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `dev_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 12)}`;
}

export function getOrCreateDeviceId(): string {
  if (typeof window === "undefined") return "";
  try {
    const existing = (window.localStorage.getItem(STORAGE_KEY) || "").trim();
    if (existing) return existing.slice(0, 64);
    const created = randomId().slice(0, 64);
    window.localStorage.setItem(STORAGE_KEY, created);
    return created;
  } catch {
    return randomId().slice(0, 64);
  }
}

export function telegramPlatformHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const headers: Record<string, string> = {};
  try {
    const deviceId = getOrCreateDeviceId();
    if (deviceId) headers["X-Device-Id"] = deviceId;
  } catch {
    // ignore
  }
  try {
    const sid = String(getAnalyticsSessionId() || "").trim();
    if (sid) headers["X-Session-Id"] = sid.slice(0, 64);
  } catch {
    // ignore
  }
  try {
    const tg = (window as unknown as { Telegram?: { WebApp?: { platform?: string; version?: string } } })
      ?.Telegram?.WebApp;
    const platform = String(tg?.platform || "").trim();
    const version = String(tg?.version || "").trim();
    if (platform) headers["X-TG-Platform"] = platform.slice(0, 32);
    if (version) headers["X-TG-Version"] = version.slice(0, 32);
  } catch {
    // ignore
  }
  return headers;
}

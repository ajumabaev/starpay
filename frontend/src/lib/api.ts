import { isDesignMode } from "@/lib/design-mode";
import { designMockFetch } from "@/lib/design-mock-api";
import { getCurrentLocale } from "@/lib/locale-preference";
import { markSessionExpired } from "@/lib/session-expired-store";

const API_PREFIX = "/api";

function getApiBase(): string {
  if (typeof window === "undefined") {
    return process.env.API_INTERNAL_URL || `http://127.0.0.1:8000${API_PREFIX}`;
  }
  return API_PREFIX;
}

export class ClientApiError extends Error {
  constructor(public code: string, public clientMessage: string, public status: number) {
    super(clientMessage);
  }
}

type ApiFetchOptions = RequestInit & {
  skipAuthRefresh?: boolean;
};

let refreshPromise: Promise<boolean> | null = null;
let reauthPromise: Promise<boolean> | null = null;
let ensureSessionPromise: Promise<boolean> | null = null;

async function waitForTelegramInitData(timeoutMs: number): Promise<string> {
  if (typeof window === "undefined") return "";
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const tg = (window as any)?.Telegram?.WebApp;
    const initData = (tg?.initData || "").trim();
    if (initData) return initData;
    try {
      tg?.ready?.();
    } catch {
      // ignore
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return String((window as any)?.Telegram?.WebApp?.initData || "").trim();
}

function clientTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

async function tryRefreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${getApiBase()}/auth/refresh`, {
          method: "POST",
          credentials: "include",
          cache: "no-store",
        });
        return res.ok;
      } catch {
        return false;
      }
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

async function tryTelegramReauth(waitMs = 2000): Promise<boolean> {
  if (typeof window === "undefined") return false;
  const initData = await waitForTelegramInitData(waitMs);
  if (!initData) return false;

  if (!reauthPromise) {
    reauthPromise = (async () => {
      try {
        const res = await fetch(`${getApiBase()}/auth/telegram`, {
          method: "POST",
          credentials: "include",
          cache: "no-store",
          headers: {
            "Content-Type": "application/json",
            "X-Telegram-Init-Data": initData,
            "Accept-Language": getCurrentLocale(),
          },
          body: JSON.stringify({
            timezone: clientTimezone(),
          }),
        });
        return res.ok;
      } catch {
        return false;
      }
    })().finally(() => {
      reauthPromise = null;
    });
  }
  return reauthPromise;
}

async function recoverSession(preferTelegram: boolean): Promise<boolean> {
  if (preferTelegram) {
    if (await tryTelegramReauth(2500)) return true;
    return tryRefreshSession();
  }
  if (await tryRefreshSession()) return true;
  return tryTelegramReauth(2500);
}

/**
 * Restore cookies: refresh access token, then Telegram re-login if needed.
 * `force` prefers a full Telegram re-auth (used after hard 401 / SSE death).
 */
export async function ensureSession(opts?: { force?: boolean }): Promise<boolean> {
  if (typeof window === "undefined") return false;
  if (isDesignMode()) return true;
  const force = !!opts?.force;

  if (force) {
    // Don't join a soft in-flight attempt — run Telegram-first recovery.
    return recoverSession(true);
  }

  if (!ensureSessionPromise) {
    ensureSessionPromise = recoverSession(false).finally(() => {
      ensureSessionPromise = null;
    });
  }
  return ensureSessionPromise;
}

async function readResponseJson<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const trimmed = text.trim();
  if (!trimmed) {
    throw new ClientApiError("INVALID_RESPONSE", "", res.status || 0);
  }
  if (trimmed.startsWith("<")) {
    throw new ClientApiError("INVALID_RESPONSE", "", res.status || 0);
  }
  try {
    return JSON.parse(trimmed) as T;
  } catch {
    throw new ClientApiError("INVALID_RESPONSE", "", res.status || 0);
  }
}

function errorFromJsonPayload(data: Record<string, unknown>, status: number): ClientApiError {
  return new ClientApiError(
    String(data.code || "REQUEST_FAILED"),
    String(data.client_message || ""),
    status,
  );
}

export async function apiFetch<T>(path: string, init: ApiFetchOptions = {}): Promise<T> {
  if (isDesignMode()) {
    try {
      return await designMockFetch<T>(path, init);
    } catch (error) {
      if (error instanceof ClientApiError) throw error;
      const err = error as { code?: string; clientMessage?: string; status?: number };
      if (err?.code && typeof err.status === "number") {
        throw new ClientApiError(err.code, err.clientMessage || "", err.status);
      }
      throw error;
    }
  }

  if (typeof navigator !== "undefined" && !navigator.onLine) {
    throw new ClientApiError("NETWORK_OFFLINE", "", 0);
  }

  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (typeof window !== "undefined") {
    headers.set("Accept-Language", getCurrentLocale());
    try {
      const { telegramPlatformHeaders } = await import("@/lib/device-id");
      const trail = telegramPlatformHeaders();
      for (const [k, v] of Object.entries(trail)) {
        if (v && !headers.has(k)) headers.set(k, v);
      }
    } catch {
      // ignore device trail failures
    }
  }

  // Telegram initData for login and /me profile sync.
  if ((path.includes("/auth/telegram") || path === "/me") && typeof window !== "undefined") {
    const initData = (window as any)?.Telegram?.WebApp?.initData;
    if (initData) headers.set("X-Telegram-Init-Data", initData);
  } else {
    headers.delete("X-Telegram-Init-Data");
  }

  const doFetch = () =>
    fetch(`${getApiBase()}${path}`, {
      ...init,
      headers,
      credentials: "include",
      cache: "no-store",
    });

  try {
    let res = await doFetch();
    if (res.status === 401 && !init.skipAuthRefresh && !path.includes("/auth/")) {
      if (await ensureSession()) {
        res = await doFetch();
      }
      // Soft recovery failed or still unauthorized — force Telegram re-login.
      if (res.status === 401) {
        if (await ensureSession({ force: true })) {
          res = await doFetch();
        }
      }
      if (res.status === 401) {
        markSessionExpired();
      }
    }
    if (!res.ok) {
      try {
        const data = await readResponseJson<Record<string, unknown>>(res);
        throw errorFromJsonPayload(data, res.status);
      } catch (error) {
        if (error instanceof ClientApiError) throw error;
        throw new ClientApiError("REQUEST_FAILED", "", res.status);
      }
    }
    return readResponseJson<T>(res);
  } catch (error) {
    if (error instanceof ClientApiError) throw error;
    throw new ClientApiError("NETWORK_ERROR", "", 0);
  }
}

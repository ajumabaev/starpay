import { isDesignMode } from "@/lib/design-mode";
import { designMockFetch } from "@/lib/design-mock-api";
import { getCurrentLocale } from "@/lib/locale-preference";
import { markSessionExpired } from "@/lib/session-expired-store";
import { getTelegramWebApp, telegramLaunchExpected } from "@/lib/telegram-webapp";

const API_PREFIX = "/api";

function getApiBase(): string {
  if (typeof window === "undefined") {
    return process.env.API_INTERNAL_URL || `http://127.0.0.1:8000${API_PREFIX}`;
  }
  return API_PREFIX;
}

export class ClientApiError extends Error {
  /** `clientMessage` is diagnostic only — never show it in UI; use `localizeApiError` + i18n toasts. */
  constructor(public code: string, public clientMessage: string, public status: number) {
    super(clientMessage);
  }
}

type ApiFetchOptions = RequestInit & {
  skipAuthRefresh?: boolean;
};

/**
 * Outcome of a session restore attempt. Only `denied` (the server said 401/403, or there is no
 * Telegram data to re-login with) means the session is really gone. `unavailable` is a network
 * failure or a 5xx — the cookies may still be valid, so the user must NOT be signed out.
 */
export type SessionRecovery = "ok" | "denied" | "unavailable";

export type RefreshSessionResult<T = unknown> = {
  state: SessionRecovery;
  user?: T;
};

let refreshPromise: Promise<RefreshSessionResult> | null = null;
let reauthPromise: Promise<SessionRecovery> | null = null;
let ensureSessionPromise: Promise<SessionRecovery> | null = null;

/** When a login / refresh last succeeded — lets in-flight 401s from before it be retried instead of expiring the new session. */
let sessionEstablishedAt = 0;

function noteSessionEstablished(): void {
  sessionEstablishedAt = Date.now();
}

function recoveryFromResponse(res: Response): SessionRecovery {
  if (res.ok) {
    noteSessionEstablished();
    return "ok";
  }
  return res.status === 401 || res.status === 403 ? "denied" : "unavailable";
}

function mergeRecovery(a: SessionRecovery, b: SessionRecovery): SessionRecovery {
  if (a === "ok" || b === "ok") return "ok";
  if (a === "unavailable" || b === "unavailable") return "unavailable";
  return "denied";
}

async function waitForTelegramInitData(timeoutMs: number): Promise<string> {
  if (typeof window === "undefined" || !telegramLaunchExpected()) return "";
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const tg = getTelegramWebApp();
    if (tg) {
      // telegram-web-app.js populates initData synchronously on load; if the object
      // already exists with empty initData, this is Telegram's in-app browser, not a Mini App.
      return String(tg.initData || "").trim();
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return String(getTelegramWebApp()?.initData || "").trim();
}

function clientTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

async function tryRefreshSessionDetail<T = unknown>(): Promise<RefreshSessionResult<T>> {
  if (!refreshPromise) {
    refreshPromise = (async (): Promise<RefreshSessionResult> => {
      try {
        const res = await fetch(`${getApiBase()}/auth/refresh`, {
          method: "POST",
          credentials: "include",
          cache: "no-store",
        });
        const state = recoveryFromResponse(res);
        if (state !== "ok") return { state };
        try {
          const data = (await res.json()) as { user?: unknown };
          return { state, user: data?.user };
        } catch {
          return { state };
        }
      } catch {
        return { state: "unavailable" };
      }
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return (await refreshPromise) as RefreshSessionResult<T>;
}

async function tryRefreshSession(): Promise<SessionRecovery> {
  return (await tryRefreshSessionDetail()).state;
}

/** Browser-only cookie refresh — never polls Telegram and returns the user payload directly. */
export async function refreshBrowserSession<T = unknown>(): Promise<RefreshSessionResult<T>> {
  if (typeof window === "undefined") return { state: "unavailable" };
  if (isDesignMode()) return { state: "ok" };
  return tryRefreshSessionDetail<T>();
}

async function tryTelegramReauth(waitMs = 2000): Promise<SessionRecovery> {
  if (typeof window === "undefined") return "unavailable";
  const initData = await waitForTelegramInitData(waitMs);
  if (!initData) return "denied";

  if (!reauthPromise) {
    reauthPromise = (async () => {
      try {
        const referralCode = getTelegramWebApp()?.initDataUnsafe?.start_param || null;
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
            referral_code: referralCode,
            timezone: clientTimezone(),
          }),
        });
        return recoveryFromResponse(res);
      } catch {
        return "unavailable";
      }
    })().finally(() => {
      reauthPromise = null;
    });
  }
  return reauthPromise;
}

async function recoverSession(preferTelegram: boolean): Promise<SessionRecovery> {
  if (preferTelegram) {
    const telegram = await tryTelegramReauth(2500);
    if (telegram === "ok") return telegram;
    return mergeRecovery(telegram, await tryRefreshSession());
  }
  const refresh = await tryRefreshSession();
  if (refresh === "ok") return refresh;
  return mergeRecovery(refresh, await tryTelegramReauth(2500));
}

/**
 * Restore cookies: refresh access token, then Telegram re-login if needed.
 * `force` prefers a full Telegram re-auth (used after hard 401 / SSE death).
 */
export async function ensureSessionState(opts?: { force?: boolean }): Promise<SessionRecovery> {
  if (typeof window === "undefined") return "unavailable";
  if (isDesignMode()) return "ok";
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

export async function ensureSession(opts?: { force?: boolean }): Promise<boolean> {
  return (await ensureSessionState(opts)) === "ok";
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

  const startedAt = Date.now();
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
      let state = await ensureSessionState();
      if (state === "ok") {
        res = await doFetch();
      }
      // Still unauthorized inside a Mini App — force a Telegram-first re-login.
      if (res.status === 401 && telegramLaunchExpected()) {
        state = await ensureSessionState({ force: true });
        if (state === "ok") {
          res = await doFetch();
        }
      }
      // A login landed while this request was in flight (e.g. a pre-login prefetch) — not a lost session.
      if (res.status === 401 && sessionEstablishedAt > startedAt) {
        res = await doFetch();
      }
      // Only a definitive refusal ends the session; a flaky network / 5xx must not sign the user out.
      if (res.status === 401 && state === "denied") {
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
    if (path.startsWith("/auth/telegram")) noteSessionEstablished();
    return readResponseJson<T>(res);
  } catch (error) {
    if (error instanceof ClientApiError) throw error;
    throw new ClientApiError("NETWORK_ERROR", "", 0);
  }
}

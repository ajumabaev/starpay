/** Browser analytics session id (sessionStorage) — shared by analytics + antifraud headers. */

const SESSION_KEY = "starpay_analytics_session";

let sessionId = "";

export function getAnalyticsSessionId(): string {
  if (sessionId) return sessionId;
  if (typeof window === "undefined") return "";
  try {
    const existing = window.sessionStorage.getItem(SESSION_KEY);
    if (existing) {
      sessionId = existing;
      return sessionId;
    }
    const created =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID().replace(/-/g, "").slice(0, 32)
        : `s_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
    sessionId = created.slice(0, 32);
    window.sessionStorage.setItem(SESSION_KEY, sessionId);
    return sessionId;
  } catch {
    return sessionId || "";
  }
}

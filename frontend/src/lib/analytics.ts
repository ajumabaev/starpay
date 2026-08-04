import { apiFetch } from "@/lib/api";

type PendingEvent = {
  event_type: string;
  path: string;
  session_id: string;
  metadata?: Record<string, unknown>;
};

const SESSION_KEY = "starpay_analytics_session";
const queue: PendingEvent[] = [];
let flushTimer: number | null = null;
let sessionId = "";

function getSessionId(): string {
  if (sessionId) return sessionId;
  if (typeof window === "undefined") return "";
  const existing = window.sessionStorage.getItem(SESSION_KEY);
  if (existing) {
    sessionId = existing;
    return sessionId;
  }
  sessionId = crypto.randomUUID().replace(/-/g, "").slice(0, 32);
  window.sessionStorage.setItem(SESSION_KEY, sessionId);
  return sessionId;
}

function scheduleFlush() {
  if (typeof window === "undefined") return;
  if (flushTimer !== null) return;
  flushTimer = window.setTimeout(() => {
    flushTimer = null;
    void flushAnalytics();
  }, 1500);
}

async function flushAnalytics() {
  if (!queue.length) return;
  const batch = queue.splice(0, 25);
  try {
    await apiFetch("/analytics/events", {
      method: "POST",
      body: JSON.stringify({ events: batch }),
    });
  } catch {
    queue.unshift(...batch);
  }
}

export function trackAnalytics(event_type: string, metadata?: Record<string, unknown>) {
  if (typeof window === "undefined") return;
  queue.push({
    event_type,
    path: window.location.pathname,
    session_id: getSessionId(),
    metadata,
  });
  if (queue.length >= 8) {
    void flushAnalytics();
    return;
  }
  scheduleFlush();
}

export function startAnalyticsSession() {
  trackAnalytics("session_start");
  trackAnalytics("page_view", { route: "/" });
}

export function stopAnalytics() {
  if (flushTimer !== null) {
    window.clearTimeout(flushTimer);
    flushTimer = null;
  }
  void flushAnalytics();
}

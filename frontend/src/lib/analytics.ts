import { apiFetch } from "@/lib/api";

type PendingEvent = {
  event_type: string;
  path: string;
  session_id: string;
  metadata?: Record<string, unknown>;
};

const SESSION_KEY = "starpay_analytics_session";
const HEARTBEAT_MS = 60_000;
const queue: PendingEvent[] = [];
let flushTimer: number | null = null;
let heartbeatTimer: number | null = null;
let sessionId = "";
let leaveBound = false;
let lifecycleStarted = false;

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

function currentPath(): string {
  if (typeof window === "undefined") return "";
  return window.location.pathname || "/";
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

function enqueue(event_type: string, metadata?: Record<string, unknown>, path?: string) {
  if (typeof window === "undefined") return;
  queue.push({
    event_type,
    path: path ?? currentPath(),
    session_id: getSessionId(),
    metadata,
  });
  if (queue.length >= 8) {
    void flushAnalytics();
    return;
  }
  scheduleFlush();
}

/** Best-effort sync flush for tab hide / unload (cookies included on same-origin). */
function flushSyncBeacon(extra?: PendingEvent) {
  if (typeof window === "undefined") return;
  const events = [...queue];
  queue.length = 0;
  if (extra) events.push(extra);
  if (!events.length) return;
  const body = JSON.stringify({ events: events.slice(0, 25) });
  try {
    if (navigator.sendBeacon) {
      const ok = navigator.sendBeacon(
        "/api/analytics/events",
        new Blob([body], { type: "application/json" }),
      );
      if (ok) return;
    }
  } catch {
    // fall through
  }
  try {
    void fetch("/api/analytics/events", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    });
  } catch {
    // ignore
  }
}

function onVisibilityChange() {
  if (typeof document === "undefined") return;
  if (document.visibilityState === "hidden") {
    flushSyncBeacon({
      event_type: "page_leave",
      path: currentPath(),
      session_id: getSessionId(),
      metadata: { reason: "hidden" },
    });
    stopHeartbeat();
  } else if (document.visibilityState === "visible" && lifecycleStarted) {
    enqueue("heartbeat", { reason: "visible" });
    startHeartbeat();
  }
}

function onPageHide() {
  flushSyncBeacon({
    event_type: "page_leave",
    path: currentPath(),
    session_id: getSessionId(),
    metadata: { reason: "pagehide" },
  });
  stopHeartbeat();
}

function bindLeaveHandlers() {
  if (typeof window === "undefined" || leaveBound) return;
  leaveBound = true;
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("pagehide", onPageHide);
}

function unbindLeaveHandlers() {
  if (typeof window === "undefined" || !leaveBound) return;
  leaveBound = false;
  document.removeEventListener("visibilitychange", onVisibilityChange);
  window.removeEventListener("pagehide", onPageHide);
}

function startHeartbeat() {
  if (typeof window === "undefined") return;
  stopHeartbeat();
  heartbeatTimer = window.setInterval(() => {
    if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
    enqueue("heartbeat");
  }, HEARTBEAT_MS);
}

function stopHeartbeat() {
  if (heartbeatTimer !== null) {
    window.clearInterval(heartbeatTimer);
    heartbeatTimer = null;
  }
}

export function trackAnalytics(event_type: string, metadata?: Record<string, unknown>) {
  enqueue(event_type, metadata);
}

export function trackRoutePageView(path: string) {
  enqueue("page_view", { route: path }, path);
}

export function startAnalyticsSession() {
  if (typeof window === "undefined") return;
  lifecycleStarted = true;
  enqueue("session_start");
  enqueue("page_view", { route: currentPath() });
  bindLeaveHandlers();
  startHeartbeat();
}

export function stopAnalytics() {
  lifecycleStarted = false;
  stopHeartbeat();
  unbindLeaveHandlers();
  if (flushTimer !== null) {
    window.clearTimeout(flushTimer);
    flushTimer = null;
  }
  flushSyncBeacon({
    event_type: "page_leave",
    path: currentPath(),
    session_id: getSessionId(),
    metadata: { reason: "stop" },
  });
}

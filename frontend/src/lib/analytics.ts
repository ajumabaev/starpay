import { apiFetch } from "@/lib/api";
import { getAnalyticsSessionId } from "@/lib/analytics-session";
import {
  getPresencePhase,
  isPresenceTouchAllowed,
  startPresenceLifecycle,
  stopPresenceLifecycle,
  subscribePresenceLifecycle,
  type PresenceSnapshot,
} from "@/lib/presence-lifecycle";

type PendingEvent = {
  event_type: string;
  path: string;
  session_id: string;
  metadata?: Record<string, unknown>;
};

const HEARTBEAT_MS = 60_000;
const queue: PendingEvent[] = [];
let flushTimer: number | null = null;
let heartbeatTimer: number | null = null;
let lifecycleStarted = false;
let pageLeaveSent = false;
let presenceUnsub: (() => void) | null = null;

function getSessionId(): string {
  return getAnalyticsSessionId();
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

function sendPageLeave(reason: "hidden" | "pagehide" | "stop") {
  if (pageLeaveSent) return;
  pageLeaveSent = true;
  flushSyncBeacon({
    event_type: "page_leave",
    path: currentPath(),
    session_id: getSessionId(),
    metadata: { reason },
  });
  stopHeartbeat();
}

function onPresenceChange(snapshot: PresenceSnapshot) {
  if (!lifecycleStarted && snapshot.phase !== "idle") return;
  if (snapshot.phase === "hidden_grace") {
    stopHeartbeat();
    return;
  }
  if (snapshot.phase === "online") {
    pageLeaveSent = false;
    if (!lifecycleStarted) return;
    enqueue("heartbeat", { reason: "visible" });
    startHeartbeat();
    return;
  }
  if (snapshot.phase === "offline") {
    const reason = snapshot.offlineReason === "pagehide" ? "pagehide" : "hidden";
    sendPageLeave(reason);
    return;
  }
  if (snapshot.phase === "idle" && snapshot.offlineReason === "stop") {
    sendPageLeave("stop");
  }
}

function startHeartbeat() {
  if (typeof window === "undefined") return;
  stopHeartbeat();
  heartbeatTimer = window.setInterval(() => {
    if (!isPresenceTouchAllowed()) return;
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
  pageLeaveSent = false;
  enqueue("session_start");
  enqueue("page_view", { route: currentPath() });
  if (!presenceUnsub) {
    presenceUnsub = subscribePresenceLifecycle(onPresenceChange);
  }
  startPresenceLifecycle();
  if (getPresencePhase() === "online") startHeartbeat();
}

export function stopAnalytics() {
  const alreadyStopped = !lifecycleStarted && pageLeaveSent;
  lifecycleStarted = false;
  stopHeartbeat();
  if (flushTimer !== null) {
    window.clearTimeout(flushTimer);
    flushTimer = null;
  }
  stopPresenceLifecycle();
  if (presenceUnsub) {
    presenceUnsub();
    presenceUnsub = null;
  }
  if (alreadyStopped) return;
  sendPageLeave("stop");
}

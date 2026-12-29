/**
 * Shared Mini App presence generation. Analytics heartbeat and SSE both follow
 * this machine so hidden / pagehide / grace cannot race each other.
 *
 * hidden → leave_gen++, 25s grace, stay connected.
 * visible during grace → leave_gen++, cancel grace.
 * grace expiry while still hidden and same leave_gen → offline.
 * pagehide while hidden → immediate offline.
 * late pagehide after visible → ignore.
 */

export const PRESENCE_HIDDEN_GRACE_MS = 25_000;

export type PresencePhase = "idle" | "online" | "hidden_grace" | "offline";

export type PresenceOfflineReason = "hidden" | "pagehide" | "stop";

export type PresenceSnapshot = {
  phase: PresencePhase;
  leaveGen: number;
  offlineReason: PresenceOfflineReason | null;
};

type PresenceListener = (snapshot: PresenceSnapshot) => void;

let phase: PresencePhase = "idle";
let leaveGen = 0;
let offlineReason: PresenceOfflineReason | null = null;
let graceTimer: number | null = null;
let bound = false;
const listeners = new Set<PresenceListener>();

function snapshot(): PresenceSnapshot {
  return { phase, leaveGen, offlineReason };
}

function emit(): void {
  const next = snapshot();
  for (const listener of listeners) listener(next);
}

function clearGraceTimer(): void {
  if (graceTimer === null || typeof window === "undefined") return;
  window.clearTimeout(graceTimer);
  graceTimer = null;
}

function isDocumentHidden(): boolean {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

function goOffline(reason: PresenceOfflineReason): void {
  clearGraceTimer();
  if (phase === "offline" || phase === "idle") return;
  phase = "offline";
  offlineReason = reason;
  emit();
}

function onGraceExpired(expectedGen: number): void {
  graceTimer = null;
  if (expectedGen !== leaveGen) return;
  if (!isDocumentHidden()) return;
  if (phase !== "hidden_grace") return;
  goOffline("hidden");
}

function armGrace(expectedGen: number): void {
  if (typeof window === "undefined") return;
  clearGraceTimer();
  graceTimer = window.setTimeout(() => {
    onGraceExpired(expectedGen);
  }, PRESENCE_HIDDEN_GRACE_MS);
}

function onVisibilityChange(): void {
  if (phase === "idle") return;
  if (document.visibilityState === "hidden") {
    leaveGen += 1;
    offlineReason = null;
    phase = "hidden_grace";
    emit();
    armGrace(leaveGen);
    return;
  }
  if (document.visibilityState === "visible") {
    leaveGen += 1;
    clearGraceTimer();
    offlineReason = null;
    phase = "online";
    emit();
  }
}

function onPageHide(): void {
  if (phase === "idle") return;
  if (!isDocumentHidden()) return;
  leaveGen += 1;
  goOffline("pagehide");
}

function bind(): void {
  if (bound || typeof window === "undefined") return;
  bound = true;
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("pagehide", onPageHide);
}

function unbind(): void {
  if (!bound || typeof window === "undefined") return;
  bound = false;
  document.removeEventListener("visibilitychange", onVisibilityChange);
  window.removeEventListener("pagehide", onPageHide);
}

export function subscribePresenceLifecycle(listener: PresenceListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getPresenceSnapshot(): PresenceSnapshot {
  return snapshot();
}

export function getPresencePhase(): PresencePhase {
  return phase;
}

/** SSE connect / presence touch only while the document is visible. */
export function isPresenceTouchAllowed(): boolean {
  return (
    phase === "online" &&
    typeof document !== "undefined" &&
    document.visibilityState === "visible"
  );
}

/** Keep an already-open Mini App SSE during the hidden grace window. */
export function isPresenceSseHoldAllowed(): boolean {
  return phase === "online" || phase === "hidden_grace";
}

export function startPresenceLifecycle(): void {
  if (typeof window === "undefined") return;
  leaveGen += 1;
  offlineReason = null;
  bind();
  if (isDocumentHidden()) {
    phase = "hidden_grace";
    emit();
    armGrace(leaveGen);
    return;
  }
  clearGraceTimer();
  phase = "online";
  emit();
}

export function stopPresenceLifecycle(): void {
  leaveGen += 1;
  clearGraceTimer();
  unbind();
  const wasActive = phase !== "idle";
  phase = "idle";
  offlineReason = wasActive ? "stop" : null;
  if (wasActive) emit();
  offlineReason = null;
}

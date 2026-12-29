import { apiFetch, ClientApiError, ensureSession } from "@/lib/api";
import { isDesignMode } from "@/lib/design-mode";
import {
  getPresencePhase,
  isPresenceSseHoldAllowed,
  subscribePresenceLifecycle,
} from "@/lib/presence-lifecycle";

export type DomainEvent = {
  event: string;
  data: Record<string, unknown>;
  created_at: string;
};

type Listener = (event: DomainEvent) => void;

const listeners = new Set<Listener>();

export function subscribeDomainEvents(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function emit(event: DomainEvent) {
  listeners.forEach((listener) => listener(event));
}

/** Local-only publish (e.g. claim success before SSE echo, design-mode). */
export function publishLocalDomainEvent(
  event: string,
  data: Record<string, unknown> = {},
): void {
  emit({
    event,
    data,
    created_at: new Date().toISOString(),
  });
}

let source: EventSource | null = null;
let reconnectTimer: number | null = null;
/**
 * Bumped whenever the stream is (re)started or stopped. An `openStream` call
 * awaits a ticket before it can connect, so it must re-check the generation
 * afterwards — otherwise a React remount leaves an orphan EventSource that the
 * browser keeps retrying with a ticket nobody tracks.
 */
let generation = 0;
/** Generation currently fetching a ticket, so we never open two at once. */
let openingGeneration: number | null = null;
/** How many mounted consumers want the stream (survives StrictMode remounts). */
let subscribers = 0;
let errorStreak = 0;
let authFailStreak = 0;
let recoverInFlight: Promise<void> | null = null;
let windowListenersBound = false;
let teardownTimer: number | null = null;
let presenceUnsub: (() => void) | null = null;

const STREAM_BACKOFF_MS = [800, 2_000, 5_000, 15_000, 30_000] as const;
const AUTH_BACKOFF_MS = [5_000, 15_000, 30_000] as const;
/**
 * Grace period before the last unmount actually closes the socket, so a
 * StrictMode double-mount or a fast route change reuses the live connection
 * instead of burning a new ticket.
 */
const TEARDOWN_GRACE_MS = 300;

function backoffFrom(table: readonly number[], streak: number): number {
  return table[Math.min(Math.max(streak, 1) - 1, table.length - 1)];
}

function isActive(): boolean {
  return subscribers > 0;
}

function documentVisible(): boolean {
  return typeof document === "undefined" || document.visibilityState === "visible";
}

/** Open / reconnect SSE only while the Mini App is visible and not grace-offline. */
function canOpenStream(): boolean {
  if (!isActive() || !documentVisible()) return false;
  const phase = getPresencePhase();
  return phase !== "offline" && phase !== "hidden_grace";
}

/** Detach handlers first: a closed EventSource must not fire our callbacks. */
function discard(es: EventSource) {
  es.onmessage = null;
  es.onerror = null;
  es.onopen = null;
  try {
    es.close();
  } catch {
    // ignore
  }
}

function closeStream() {
  if (source) {
    discard(source);
    source = null;
  }
}

function clearReconnectTimer() {
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function scheduleReconnect(delayMs: number) {
  if (!canOpenStream()) return;
  clearReconnectTimer();
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = null;
    void openStream();
  }, delayMs);
}

async function recoverSessionAndReconnect(reason: string) {
  if (!canOpenStream()) return;
  if (!recoverInFlight) {
    recoverInFlight = (async () => {
      // Soft refresh first — most 401s are just an expired access cookie.
      let ok = await ensureSession();
      if (!ok) ok = await ensureSession({ force: true });
      if (!canOpenStream()) return;
      if (ok) {
        authFailStreak = 0;
        scheduleReconnect(400);
        return;
      }
      authFailStreak += 1;
      const delay = backoffFrom(AUTH_BACKOFF_MS, authFailStreak);
      console.warn(
        `[sse] session recovery failed (${reason}), retry in ${delay}ms (streak=${authFailStreak})`,
      );
      scheduleReconnect(delay);
    })().finally(() => {
      recoverInFlight = null;
    });
  }
  await recoverInFlight;
}

async function openStream() {
  if (typeof window === "undefined" || !canOpenStream()) return;
  if (openingGeneration === generation) return;

  const gen = generation;
  openingGeneration = gen;
  closeStream();

  try {
    const { ticket } = await apiFetch<{ ticket: string }>("/sse/ticket");
    if (gen !== generation || !canOpenStream()) return;

    const es = new EventSource(`/api/sse/stream?ticket=${encodeURIComponent(ticket)}`);
    source = es;

    /** Always close `es`, even when it is already an orphan. */
    const retire = (delayMs: number | null) => {
      discard(es);
      const owned = source === es;
      if (owned) source = null;
      if (!owned || gen !== generation || delayMs === null) return;
      if (!canOpenStream()) return;
      scheduleReconnect(delayMs);
    };

    es.addEventListener("connected", () => {
      errorStreak = 0;
      authFailStreak = 0;
      // Redis pub/sub has no backlog — after (re)connect, pages should soft-resync.
      emit({
        event: "sse.connected",
        data: {},
        created_at: new Date().toISOString(),
      });
    });

    // Server hit its max stream duration — rotate with a fresh ticket.
    es.addEventListener("reconnect", () => {
      errorStreak = 0;
      retire(250);
    });

    es.onmessage = (message) => {
      try {
        const parsed = JSON.parse(message.data) as DomainEvent;
        if (parsed?.event) emit(parsed);
      } catch {
        // Ignore malformed frames.
      }
    };

    es.onerror = () => {
      // A dead stream cannot tell us its status, and the browser would retry the
      // same (possibly expired) ticket. Take over with our own backoff instead.
      errorStreak += 1;
      retire(isActive() ? backoffFrom(STREAM_BACKOFF_MS, errorStreak) : null);
    };
  } catch (error) {
    if (gen !== generation || !canOpenStream()) return;
    const status = error instanceof ClientApiError ? error.status : 0;
    if (status === 401) {
      void recoverSessionAndReconnect("ticket_401");
      return;
    }
    errorStreak += 1;
    // Backend or tunnel briefly unavailable (dev autoreload, Cloudflare 502).
    const gateway = status === 502 || status === 503 || status === 504;
    scheduleReconnect(gateway ? 1_200 : backoffFrom(STREAM_BACKOFF_MS, errorStreak));
  } finally {
    if (openingGeneration === gen) openingGeneration = null;
  }
}

/** Revive a stream that died while the tab was hidden or offline. */
function ensureAlive() {
  if (!canOpenStream()) return;
  if (reconnectTimer !== null || openingGeneration !== null) return;
  if (source && source.readyState !== EventSource.CLOSED) return;
  errorStreak = 0;
  scheduleReconnect(200);
}

function pauseStreamForOffline() {
  generation += 1;
  openingGeneration = null;
  recoverInFlight = null;
  clearReconnectTimer();
  closeStream();
}

function onPresenceChange() {
  if (!isActive()) return;
  if (canOpenStream()) {
    ensureAlive();
    return;
  }
  if (isPresenceSseHoldAllowed()) return;
  if (getPresencePhase() === "idle") return;
  pauseStreamForOffline();
}

function onVisibilityChange() {
  if (document.visibilityState === "visible") ensureAlive();
}

function bindWindowListeners() {
  if (windowListenersBound || typeof window === "undefined") return;
  windowListenersBound = true;
  window.addEventListener("online", ensureAlive);
  document.addEventListener("visibilitychange", onVisibilityChange);
  if (!presenceUnsub) {
    presenceUnsub = subscribePresenceLifecycle(() => {
      onPresenceChange();
    });
  }
}

function unbindWindowListeners() {
  if (!windowListenersBound || typeof window === "undefined") return;
  windowListenersBound = false;
  window.removeEventListener("online", ensureAlive);
  document.removeEventListener("visibilitychange", onVisibilityChange);
  if (presenceUnsub) {
    presenceUnsub();
    presenceUnsub = null;
  }
}

/**
 * Reference-counted: several mounts (or a StrictMode double-mount) share one
 * connection, and the stream only closes once the last consumer unmounts.
 */
export function startDomainEventStream(): () => void {
  if (typeof window === "undefined" || isDesignMode()) {
    return () => {};
  }

  const resumed = teardownTimer !== null;
  if (teardownTimer !== null) {
    window.clearTimeout(teardownTimer);
    teardownTimer = null;
  }

  subscribers += 1;
  bindWindowListeners();

  if (subscribers === 1) {
    if (resumed) {
      // Connection survived the grace period; only reopen if it really died.
      ensureAlive();
    } else if (canOpenStream()) {
      generation += 1;
      errorStreak = 0;
      authFailStreak = 0;
      void openStream();
    }
  }

  let released = false;
  return () => {
    if (released) return;
    released = true;
    subscribers = Math.max(0, subscribers - 1);
    if (subscribers > 0 || teardownTimer !== null) return;
    teardownTimer = window.setTimeout(() => {
      teardownTimer = null;
      stopDomainEventStream();
    }, TEARDOWN_GRACE_MS);
  };
}

export function stopDomainEventStream() {
  subscribers = 0;
  generation += 1;
  openingGeneration = null;
  errorStreak = 0;
  authFailStreak = 0;
  recoverInFlight = null;
  if (teardownTimer !== null) {
    window.clearTimeout(teardownTimer);
    teardownTimer = null;
  }
  clearReconnectTimer();
  closeStream();
  unbindWindowListeners();
}

/** Close Mini App SSE after presence grace / pagehide without dropping subscribers. */
export function pauseDomainEventStreamForPresence(): void {
  if (typeof window === "undefined") return;
  pauseStreamForOffline();
}

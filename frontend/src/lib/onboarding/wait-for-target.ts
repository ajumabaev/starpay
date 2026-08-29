const DEFAULT_OPTIONAL_WAIT_MS = 6_000;
const DEFAULT_REQUIRED_WAIT_MS = 20_000;
const POLL_MS = 120;

export function resolveWaitTimeoutMs(step: {
  optional?: boolean;
  waitTimeoutMs?: number;
}): number {
  if (step.waitTimeoutMs != null) return step.waitTimeoutMs;
  return step.optional ? DEFAULT_OPTIONAL_WAIT_MS : DEFAULT_REQUIRED_WAIT_MS;
}

/** Poll DOM until `selector` matches or timeout. */
export function waitForTarget(
  selector: string,
  timeoutMs: number,
  onFound: (el: Element) => void,
  onTimeout: () => void,
  isReady?: (el: Element) => boolean,
): () => void {
  let cancelled = false;
  let observer: MutationObserver | null = null;
  let interval: number | null = null;
  let timeout: number | null = null;

  const cleanup = () => {
    observer?.disconnect();
    observer = null;
    if (interval != null) {
      window.clearInterval(interval);
      interval = null;
    }
    if (timeout != null) {
      window.clearTimeout(timeout);
      timeout = null;
    }
  };

  const finish = (el: Element) => {
    if (cancelled) return;
    cancelled = true;
    cleanup();
    onFound(el);
  };

  const fail = () => {
    if (cancelled) return;
    cancelled = true;
    cleanup();
    onTimeout();
  };

  const tryFind = () => {
    const el = document.querySelector(selector);
    if (el && (!isReady || isReady(el))) {
      finish(el);
      return true;
    }
    return false;
  };

  if (tryFind()) return () => undefined;

  observer = new MutationObserver(() => {
    tryFind();
  });
  observer.observe(document.body, { childList: true, subtree: true, attributes: true });

  interval = window.setInterval(() => {
    tryFind();
  }, POLL_MS);

  timeout = window.setTimeout(fail, timeoutMs);

  return () => {
    if (cancelled) return;
    cancelled = true;
    cleanup();
  };
}

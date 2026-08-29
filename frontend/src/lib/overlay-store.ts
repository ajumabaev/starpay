/** Exclusive overlay registry — at most one modal/sheet id active at a time. */

type Listener = () => void;

type OverlayEntry = {
  id: string;
  /**
   * When true, floating bottom nav / page CTA hide.
   * Prefer false for sheets/modals — backdrop already covers chrome; unmounting
   * nav causes a bottom flash / layout jump in Telegram WebView.
   */
  hideNav: boolean;
};

let activeOverlay: OverlayEntry | null = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function subscribeOverlay(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getActiveOverlayId() {
  return activeOverlay?.id ?? null;
}

/** True when the active overlay should tuck away the floating bottom chrome. */
export function getActiveOverlayHidesNav() {
  return Boolean(activeOverlay?.hideNav);
}

/** Open this overlay; any previously active overlay closes automatically. */
export function claimOverlay(id: string, opts?: { hideNav?: boolean }) {
  const hideNav = opts?.hideNav === true;
  if (activeOverlay?.id === id && activeOverlay.hideNav === hideNav) return;
  activeOverlay = { id, hideNav };
  emit();
}

export function releaseOverlay(id?: string) {
  if (!activeOverlay) return;
  if (id && activeOverlay.id !== id) return;
  activeOverlay = null;
  emit();
}

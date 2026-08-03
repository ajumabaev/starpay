/** Exclusive overlay registry — at most one modal/sheet id active at a time. */

type Listener = () => void;

let activeOverlayId: string | null = null;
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
  return activeOverlayId;
}

/** Open this overlay; any previously active overlay closes automatically. */
export function claimOverlay(id: string) {
  if (activeOverlayId === id) return;
  activeOverlayId = id;
  emit();
}

export function releaseOverlay(id?: string) {
  if (!activeOverlayId) return;
  if (id && activeOverlayId !== id) return;
  activeOverlayId = null;
  emit();
}

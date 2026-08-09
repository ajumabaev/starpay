type Listener = () => void;

export type HeaderTitleState =
  | { mode: "idle" }
  | { mode: "loading" }
  | { mode: "title"; title: string };

let state: HeaderTitleState = { mode: "idle" };
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function getHeaderTitleState(): HeaderTitleState {
  return state;
}

/** @deprecated Prefer getHeaderTitleState — kept for narrow title string reads. */
export function getHeaderTitleOverride(): string | null {
  return state.mode === "title" ? state.title : null;
}

export function subscribeHeaderTitle(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setHeaderTitleOverride(title: string | null): void {
  const next = (title || "").trim();
  if (!next) {
    clearHeaderTitleOverride();
    return;
  }
  if (state.mode === "title" && state.title === next) return;
  state = { mode: "title", title: next };
  emit();
}

export function setHeaderTitleLoading(): void {
  if (state.mode === "loading") return;
  state = { mode: "loading" };
  emit();
}

export function clearHeaderTitleOverride(): void {
  if (state.mode === "idle") return;
  state = { mode: "idle" };
  emit();
}

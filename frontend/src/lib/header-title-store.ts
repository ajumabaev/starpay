type Listener = () => void;

let overrideTitle: string | null = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function getHeaderTitleOverride(): string | null {
  return overrideTitle;
}

export function subscribeHeaderTitle(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setHeaderTitleOverride(title: string | null): void {
  const next = (title || "").trim() || null;
  if (overrideTitle === next) return;
  overrideTitle = next;
  emit();
}

export function clearHeaderTitleOverride(): void {
  if (overrideTitle == null) return;
  overrideTitle = null;
  emit();
}

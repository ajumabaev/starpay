type Listener = () => void;

export type PageOnboardingReadyState = {
  page: string;
  ready: boolean;
  /** List/catalog has no rows — optional item steps skip quickly. */
  emptyList?: boolean;
};

let current: PageOnboardingReadyState | null = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function setPageOnboardingReady(
  page: string,
  ready: boolean,
  opts?: { emptyList?: boolean },
) {
  const emptyList = opts?.emptyList ?? false;
  if (!ready) {
    if (current?.page === page) current = null;
    emit();
    return;
  }
  if (
    current?.page === page &&
    current.ready === ready &&
    Boolean(current.emptyList) === emptyList
  ) {
    return;
  }
  current = { page, ready, emptyList };
  emit();
}

export function getPageOnboardingReady() {
  return current;
}

export function subscribePageOnboardingReady(listener: Listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

type Listener = () => void;

let sessionActive = false;
const listeners = new Set<Listener>();

export function setOnboardingSessionActive(next: boolean) {
  if (sessionActive === next) return;
  sessionActive = next;
  listeners.forEach((l) => l());
}

export function getOnboardingSessionActive() {
  return sessionActive;
}

export function subscribeOnboardingSessionActive(listener: Listener) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

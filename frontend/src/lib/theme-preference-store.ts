import {
  isKnownThemeMode,
  readStoredThemeMode,
  writeStoredThemeMode,
  type AppThemeMode,
} from "@/lib/app-theme";

type Listener = () => void;

let optimistic: AppThemeMode | null = null;
const listeners = new Set<Listener>();

function notify(): void {
  listeners.forEach((listener) => listener());
}

type ResolveThemeOptions = {
  /** Marketing landing guests — ignore profile/storage and follow OS. */
  forceSystem?: boolean;
};

/** Active theme preference for UI + document (optimistic → profile → localStorage). */
export function resolveThemePreference(
  userMode?: string,
  opts?: ResolveThemeOptions,
): AppThemeMode {
  if (opts?.forceSystem) return "system";
  if (optimistic) return optimistic;
  if (isKnownThemeMode(userMode)) return userMode;
  return readStoredThemeMode();
}

export function subscribeThemePreference(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getThemePreferenceSnapshot(): AppThemeMode {
  return optimistic ?? readStoredThemeMode();
}

/** Server / bootstrap — profile wins; clears optimistic. */
export function adoptThemePreference(userMode?: string): AppThemeMode {
  const next = isKnownThemeMode(userMode) ? userMode : readStoredThemeMode();
  optimistic = null;
  writeStoredThemeMode(next);
  notify();
  return next;
}

export function setOptimisticThemePreference(next: AppThemeMode): void {
  optimistic = next;
  writeStoredThemeMode(next);
  notify();
}

export function clearOptimisticThemePreference(): void {
  if (optimistic === null) return;
  optimistic = null;
  notify();
}
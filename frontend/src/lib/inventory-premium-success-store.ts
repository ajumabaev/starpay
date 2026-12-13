export type InventoryPremiumSuccessSnapshot = {
  premium_months: number;
  recipient: string;
  completed_at: string;
};

const STORAGE_KEY = "starpay:inventory-premium-success";

function isSnapshot(value: unknown): value is InventoryPremiumSuccessSnapshot {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.premium_months === "number" &&
    [3, 6, 12].includes(row.premium_months) &&
    typeof row.recipient === "string" &&
    typeof row.completed_at === "string"
  );
}

export function setInventoryPremiumSuccessSnapshot(snapshot: InventoryPremiumSuccessSnapshot) {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
  } catch {
    /* ignore quota / private mode */
  }
}

export function peekInventoryPremiumSuccessSnapshot(): InventoryPremiumSuccessSnapshot | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return isSnapshot(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function clearInventoryPremiumSuccessSnapshot() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    /* ignore */
  }
}
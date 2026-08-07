import { newIdempotencyKey } from "@/lib/orders";

export type RewardWithdrawDraft = {
  amount: string;
  destination_address: string;
  idempotency_key: string | null;
};

type Listener = () => void;

const STORAGE_KEY = "starpay:reward-withdraw-draft";

const initial: RewardWithdrawDraft = {
  amount: "",
  destination_address: "",
  idempotency_key: null,
};

let draft: RewardWithdrawDraft = { ...initial };
let hydrated = false;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

function isValidStored(value: unknown): value is RewardWithdrawDraft {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.amount === "string" &&
    typeof row.destination_address === "string" &&
    (row.idempotency_key === null || typeof row.idempotency_key === "string")
  );
}

function loadFromStorage(): RewardWithdrawDraft {
  if (typeof window === "undefined") return { ...initial };
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...initial };
    const parsed: unknown = JSON.parse(raw);
    if (!isValidStored(parsed)) return { ...initial };
    return {
      amount: parsed.amount,
      destination_address: parsed.destination_address,
      idempotency_key: parsed.idempotency_key,
    };
  } catch {
    return { ...initial };
  }
}

function persist() {
  if (typeof window === "undefined") return;
  try {
    if (!draft.idempotency_key) {
      window.sessionStorage.removeItem(STORAGE_KEY);
      return;
    }
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(draft));
  } catch {
    // Private mode / quota — keep in-memory draft only.
  }
}

function ensureHydrated() {
  if (hydrated || typeof window === "undefined") return;
  hydrated = true;
  draft = loadFromStorage();
}

export function getRewardWithdrawDraft(): RewardWithdrawDraft {
  ensureHydrated();
  return draft;
}

export function subscribeRewardWithdrawDraft(listener: Listener): () => void {
  ensureHydrated();
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setRewardWithdrawDraft(input: {
  amount: string;
  destination_address: string;
}): void {
  ensureHydrated();
  draft = {
    amount: input.amount,
    destination_address: input.destination_address,
    idempotency_key: newIdempotencyKey(),
  };
  persist();
  emit();
}

export function resetRewardWithdrawDraft(): void {
  ensureHydrated();
  draft = { ...initial };
  persist();
  emit();
}

export function isRewardWithdrawDraftReady(d: RewardWithdrawDraft): boolean {
  return (
    Number(d.amount) > 0 &&
    d.destination_address.trim().length > 0 &&
    typeof d.idempotency_key === "string" &&
    d.idempotency_key.length > 0
  );
}

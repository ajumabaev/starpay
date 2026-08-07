"use client";

export type BottomCtaState = {
  label: string;
  disabled?: boolean;
  loading?: boolean;
  onClick: () => void;
  secondary?: {
    ariaLabel: string;
    disabled?: boolean;
    onClick: () => void;
    icon: "copy";
  };
} | null;

type Listener = () => void;

let cta: BottomCtaState = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function getBottomCta(): BottomCtaState {
  return cta;
}

export function subscribeBottomCta(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setBottomCta(next: BottomCtaState): void {
  cta = next;
  emit();
}

export function clearBottomCta(): void {
  if (cta == null) return;
  cta = null;
  emit();
}

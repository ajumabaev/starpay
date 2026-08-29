"use client";

export type BottomCtaSecondary = {
  ariaLabel: string;
  disabled?: boolean;
  loading?: boolean;
  onClick: () => void;
  /** Text button (e.g. dual inventory actions). */
  label?: string;
  /** Icon-only affordance (e.g. copy). */
  icon?: "copy";
};

export type BottomCtaState = {
  label: string;
  disabled?: boolean;
  loading?: boolean;
  onClick: () => void;
  /** Primary button style; defaults to filled primary. */
  variant?: "primary" | "secondary";
  secondary?: BottomCtaSecondary;
  /** Render labeled secondary before primary (e.g. withdraw left, sell right). */
  secondaryFirst?: boolean;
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

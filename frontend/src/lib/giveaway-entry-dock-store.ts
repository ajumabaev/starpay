"use client";

type Listener = () => void;

let active = false;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function getGiveawayEntryDockActive(): boolean {
  return active;
}

export function subscribeGiveawayEntryDock(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setGiveawayEntryDockActive(next: boolean): void {
  if (active === next) return;
  active = next;
  emit();
}
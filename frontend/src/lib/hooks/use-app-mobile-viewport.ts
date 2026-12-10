"use client";

import { useSyncExternalStore } from "react";

import { APP_DESKTOP_MQ } from "@/lib/app-sidebar";

function subscribeAppMobileViewport(onStoreChange: () => void) {
  const mq = window.matchMedia(APP_DESKTOP_MQ);
  mq.addEventListener("change", onStoreChange);
  return () => mq.removeEventListener("change", onStoreChange);
}

function getAppMobileViewportSnapshot() {
  return !window.matchMedia(APP_DESKTOP_MQ).matches;
}

/** True below Tailwind `lg` (1024px) — mobile shop chrome, bottom nav, announcement carousel. */
export function useAppMobileViewport(): boolean {
  return useSyncExternalStore(
    subscribeAppMobileViewport,
    getAppMobileViewportSnapshot,
    () => false,
  );
}
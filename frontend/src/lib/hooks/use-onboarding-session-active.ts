"use client";

import { useSyncExternalStore } from "react";

import {
  getOnboardingSessionActive,
  subscribeOnboardingSessionActive,
} from "@/lib/onboarding/session";

export function useOnboardingSessionActive() {
  return useSyncExternalStore(
    subscribeOnboardingSessionActive,
    getOnboardingSessionActive,
    () => false,
  );
}

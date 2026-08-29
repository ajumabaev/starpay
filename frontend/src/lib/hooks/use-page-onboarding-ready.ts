"use client";

import { useEffect } from "react";

import { setPageOnboardingReady } from "@/lib/onboarding/page-ready";

/** Signal that a page finished skeleton/data loading and can start onboarding. */
export function usePageOnboardingReady(
  page: string,
  ready: boolean,
  opts?: { emptyList?: boolean },
) {
  useEffect(() => {
    setPageOnboardingReady(page, ready, opts);
    return () => setPageOnboardingReady(page, false);
  }, [page, ready, opts?.emptyList]);
}

import type { Me } from "@/components/auth-provider";

import {
  mergeMeWithOnboardingCache,
  onboardingProgressDiff,
  writeOnboardingCache,
} from "@/lib/onboarding/cache";
import { queueOnboardingSync } from "@/lib/onboarding/sync";

/** Apply durable local onboarding cache to /me and re-queue unsynced deltas. */
export function adoptMeOnboardingProgress(me: Me): Me {
  const merged = mergeMeWithOnboardingCache(me);
  if (merged !== me) {
    writeOnboardingCache(
      merged.id,
      merged.onboarding_pages_visited ?? [],
      merged.onboarding_elements_seen ?? [],
    );
    const diff = onboardingProgressDiff(me, merged);
    if (diff.pages.length || diff.elements.length) {
      queueOnboardingSync(diff);
    }
  }
  return merged;
}

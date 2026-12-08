"use client";

import { useCallback, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import {
  emptyPromoCells,
  PROMOCODE_SEGMENT_LENGTH,
  PromocodeSegmentInput,
} from "@/components/profile/promocode-segment-input";
import { showApiErrorToast } from "@/lib/api-errors";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import {
  redeemPromocode,
  showPromocodeErrorToast,
  showPromocodeOutcomeToast,
} from "@/lib/promocode-redeem-client";
import { invalidateQueryCache } from "@/lib/query-cache";

export default function ProfilePromocodePage() {
  const { locale, user, refreshMe, updateMe } = useAuth();
  const t = dictionaries[locale];
  const [slots, setSlots] = useState(() => emptyPromoCells(PROMOCODE_SEGMENT_LENGTH));
  const [loading, setLoading] = useState(false);
  const pendingRef = useRef(0);

  usePageOnboardingReady("/profile/promocode", true);

  const codeComplete =
    slots.length === PROMOCODE_SEGMENT_LENGTH &&
    slots.every((c) => c.length === 1);

  const onActivate = useCallback(async () => {
    const code = slots.join("");
    const normalized = code.trim().toUpperCase();
    if (normalized.length < PROMOCODE_SEGMENT_LENGTH) return;
    pendingRef.current += 1;
    setLoading(true);
    try {
      const result = await redeemPromocode(normalized);
      if (result.outcome === "credited") {
        if (user) {
          updateMe({ ...user, reward_stars: result.reward_stars_available });
        } else {
          await refreshMe();
        }
        invalidateQueryCache("/rewards");
        setSlots(emptyPromoCells(PROMOCODE_SEGMENT_LENGTH));
      }
      showPromocodeOutcomeToast(locale, result, normalized);
    } catch (error) {
      if (!showPromocodeErrorToast(error, locale)) {
        showApiErrorToast(error, locale);
      }
    } finally {
      pendingRef.current = Math.max(0, pendingRef.current - 1);
      setLoading(pendingRef.current > 0);
    }
  }, [slots, locale, user, updateMe, refreshMe]);

  useBottomCta({
    label: t.promocodeActivate,
    disabled: !codeComplete,
    loading,
    onClick: () => void onActivate(),
  });

  return (
    <PageContainer maxWidth="buy-form" className="flex min-h-0 flex-1 flex-col !pb-16 !pt-4">
      <div className="flex w-full flex-1 flex-col items-center justify-center gap-4 px-4 pt-16 pb-40 lg:pb-44">
        <p className="w-full text-center text-sm leading-relaxed text-muted-foreground">
          {t.promocodeHelp}
        </p>
        <PromocodeSegmentInput
          className="w-full max-w-[19rem]"
          disabled={loading}
          onSlotsChange={setSlots}
          aria-label={t.promocodePlaceholder}
        />
      </div>
    </PageContainer>
  );
}
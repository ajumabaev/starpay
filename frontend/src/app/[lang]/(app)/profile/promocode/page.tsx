"use client";

import { useCallback, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import {
  emptyPromoCells,
  PROMOCODE_SEGMENT_LENGTH,
  PromocodeSegmentInput,
} from "@/components/profile/promocode-segment-input";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { redeemPromocodeClient } from "@/lib/promocode-redeem-client";
import { showToast } from "@/lib/toast-store";

export default function ProfilePromocodePage() {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const [slots, setSlots] = useState(() => emptyPromoCells(PROMOCODE_SEGMENT_LENGTH));
  const [submitting, setSubmitting] = useState(false);

  usePageOnboardingReady("/profile/promocode", true);

  const codeComplete =
    slots.length === PROMOCODE_SEGMENT_LENGTH &&
    slots.every((c) => c.length === 1);

  const onActivate = useCallback(async () => {
    const code = slots.join("");
    const normalized = code.trim().toUpperCase();
    if (normalized.length < PROMOCODE_SEGMENT_LENGTH || submitting) return;
    setSubmitting(true);
    try {
      const outcome = await redeemPromocodeClient(normalized);
      if (outcome === "not_found") {
        showToast(t.promocodeNotFound, "error", 4500, "promocode:not-found", false);
      }
    } finally {
      setSubmitting(false);
    }
  }, [slots, submitting, t.promocodeNotFound]);

  useBottomCta({
    label: t.promocodeActivate,
    disabled: !codeComplete || submitting,
    loading: submitting,
    onClick: () => void onActivate(),
  });

  return (
    <PageContainer maxWidth="buy-form" className="flex min-h-0 flex-1 flex-col !pb-16 !pt-4">
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 pt-16 pb-40 lg:pb-44">
        <div className="flex w-full max-w-[19rem] flex-col items-center gap-4">
          <p className="text-center text-sm leading-relaxed text-muted-foreground">
            {t.promocodeHelp}
          </p>
          <PromocodeSegmentInput
            className="w-full"
            disabled={submitting}
            onSlotsChange={setSlots}
            aria-label={t.promocodePlaceholder}
          />
        </div>
      </div>
    </PageContainer>
  );
}
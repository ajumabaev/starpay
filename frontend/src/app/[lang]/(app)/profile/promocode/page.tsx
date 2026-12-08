"use client";

import { useCallback, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { showToast } from "@/lib/toast-store";

export default function ProfilePromocodePage() {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const [code, setCode] = useState("");
  const [submitting, setSubmitting] = useState(false);

  usePageOnboardingReady("/profile/promocode", true);

  const canActivate = code.trim().length >= 2 && !submitting;

  const onActivate = useCallback(async () => {
    const normalized = code.trim().toUpperCase();
    if (normalized.length < 2 || submitting) return;
    setSubmitting(true);
    try {
      await apiFetch<{ ok?: boolean }>("/promo-codes/redeem", {
        method: "POST",
        body: JSON.stringify({ code: normalized }),
      });
      setCode("");
      showToast(t.promocodeSuccess, "success");
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setSubmitting(false);
    }
  }, [code, locale, submitting, t.promocodeSuccess]);

  useBottomCta({
    label: t.promocodeActivate,
    disabled: !canActivate,
    loading: submitting,
    onClick: () => void onActivate(),
  });

  return (
    <PageContainer className="flex max-w-[600px] flex-col gap-4 lg:mx-auto">
      <p className="text-sm leading-relaxed text-muted-foreground">{t.promocodeHelp}</p>
      <label className="block">
        <span className="sr-only">{t.promocodePlaceholder}</span>
        <input
          type="text"
          inputMode="text"
          autoCapitalize="characters"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          value={code}
          onChange={(event) => setCode(event.target.value)}
          placeholder={t.promocodePlaceholder}
          className={cn(
            "starpay-field h-12 w-full rounded-full border border-border bg-surface",
            "px-4 text-center text-[12.5px] font-medium tracking-wide text-foreground",
            "outline-none focus:border-primary",
          )}
        />
      </label>
    </PageContainer>
  );
}
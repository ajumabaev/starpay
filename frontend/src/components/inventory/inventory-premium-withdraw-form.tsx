"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { InventoryPremiumConfirmSheet } from "@/components/inventory/inventory-premium-confirm-sheet";
import { InventoryPremiumPeriodField } from "@/components/inventory/inventory-premium-period-field";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { BuyFormSkeleton } from "@/components/ui/skeleton";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import type { InventoryPremiumPage } from "@/lib/inventory-premium";
import { setInventoryPremiumSuccessSnapshot } from "@/lib/inventory-premium-success-store";
import { invalidateQueryCache } from "@/lib/query-cache";
import { PREMIUM_MONTHS } from "@/components/home/buy-premium-form";

const VALID_MONTHS = new Set<number>(PREMIUM_MONTHS);

export function InventoryPremiumWithdrawForm({ months }: { months: number }) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [submitAttempted, setSubmitAttempted] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const monthsValid = VALID_MONTHS.has(months);

  const stockQuery = useCachedQuery<InventoryPremiumPage>(
    monthsValid ? "inventory:premium:stock" : null,
    async () => apiFetch<InventoryPremiumPage>("/inventory/premium?page=1&page_size=48"),
    { staleMs: 30_000 },
  );

  const available = useMemo(() => {
    if (!monthsValid) return 0;
    const items = stockQuery.data?.items ?? [];
    return items.filter(
      (row) =>
        row.premium_months === months &&
        (!row.status || row.status === "in_inventory"),
    ).length;
  }, [months, monthsValid, stockQuery.data?.items]);

  useEffect(() => {
    if (!monthsValid) {
      router.replace("/inventory/premium");
    }
  }, [monthsValid, router]);

  const loading = monthsValid && stockQuery.loading && stockQuery.data == null;
  const periodLabel = monthsValid ? premiumPeriodLabel(t, months) : "";
  usePageHeaderTitle(t.inventoryPremiumActivate, { loading });
  usePageOnboardingReady(`/inventory/premium/${months}`, !loading && available > 0);

  const canOpenConfirm =
    monthsValid &&
    available > 0 &&
    recipient.valid &&
    !recipient.checking &&
    !submitting;

  const onOpenConfirm = useCallback(() => {
    setSubmitAttempted(true);
    recipientRef.current?.validate();
    if (!canOpenConfirm) return;
    setConfirmOpen(true);
  }, [canOpenConfirm]);

  const onConfirm = useCallback(async () => {
    if (!canOpenConfirm || submitting) return false;
    setSubmitting(true);
    try {
      await apiFetch<{ ok?: boolean }>("/inventory/premium/redeem", {
        method: "POST",
        body: JSON.stringify({
          premium_months: months,
          quantity: 1,
          recipient: recipient.normalized,
        }),
      });
      invalidateQueryCache("inventory:premium");
      invalidateQueryCache("inventory:history");
      noteLocalDomainMutation(["inventory"]);
      setConfirmOpen(false);
      setInventoryPremiumSuccessSnapshot({
        premium_months: months,
        recipient: recipient.normalized,
        completed_at: new Date().toISOString(),
      });
      router.push(`/inventory/premium/${months}/success`);
      return true;
    } catch (err) {
      showApiErrorToast(err, locale);
      return false;
    } finally {
      setSubmitting(false);
    }
  }, [
    canOpenConfirm,
    locale,
    recipient.normalized,
    router,
    months,
    submitting,
  ]);

  const showForm = monthsValid && !loading && available > 0;

  useBottomCta({
    enabled: showForm,
    label: t.inventoryPremiumContinue,
    disabled: !canOpenConfirm || confirmOpen,
    loading: submitting,
    onClick: onOpenConfirm,
  });

  if (!monthsValid) return null;

  if (loading) {
    return (
      <PageContainer maxWidth="buy-form">
        <BuyFormSkeleton />
      </PageContainer>
    );
  }

  if (available <= 0) {
    return (
      <PageContainer maxWidth="buy-form" className="text-center text-sm text-muted">
        {t.inventoryPremiumEmpty}
      </PageContainer>
    );
  }

  return (
    <PageContainer maxWidth="buy-form" className="flex flex-col gap-4">
      <RecipientUsernameField
        ref={recipientRef}
        inputId="starpay-inventory-premium-recipient"
        forceError={submitAttempted}
        onStateChange={setRecipient}
        asset="PREMIUM"
        months={months}
      />

      <InventoryPremiumPeriodField label={t.period} value={periodLabel} />

      <InventoryPremiumConfirmSheet
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        onConfirm={onConfirm}
        premiumMonths={months}
        recipient={recipient.normalized}
        confirming={submitting}
      />
    </PageContainer>
  );
}

export function parseInventoryPremiumMonthsParam(raw: string | undefined): number | null {
  const n = Number(raw);
  if (!Number.isFinite(n) || !VALID_MONTHS.has(n)) return null;
  return n;
}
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
import {
  isInventoryPremiumGrantInStock,
  type InventoryPremiumGrant,
  type InventoryPremiumPage,
} from "@/lib/inventory-premium";
import {
  markQueryCacheStale,
  peekQueryCache,
  removePagedQueryItem,
  writeQueryCache,
} from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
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
      (row) => row.premium_months === months && isInventoryPremiumGrantInStock(row),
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
      const res = await apiFetch<{ ok?: boolean; items?: { id: string }[] }>(
        "/inventory/premium/redeem",
        {
          method: "POST",
          body: JSON.stringify({
            premium_months: months,
            quantity: 1,
            recipient: recipient.normalized,
          }),
        },
      );
      const redeemedIds = new Set((res.items ?? []).map((row) => row.id).filter(Boolean));
      const makeDropPredicate = () => {
        let fallbackDrops = redeemedIds.size === 0 ? 1 : 0;
        return (row: InventoryPremiumGrant) => {
          if (redeemedIds.has(row.id)) return true;
          if (
            fallbackDrops > 0 &&
            row.premium_months === months &&
            isInventoryPremiumGrantInStock(row)
          ) {
            fallbackDrops -= 1;
            return true;
          }
          return false;
        };
      };
      removePagedQueryItem<InventoryPremiumGrant>("inventory:premium", makeDropPredicate());
      const stock = peekQueryCache<InventoryPremiumPage>("inventory:premium:stock");
      if (stock?.items) {
        const dropFromStock = makeDropPredicate();
        let removed = 0;
        const nextItems = stock.items.filter((row) => {
          if (dropFromStock(row)) {
            removed += 1;
            return false;
          }
          return true;
        });
        if (removed > 0) {
          writeQueryCache("inventory:premium:stock", {
            ...stock,
            items: nextItems,
            total: Math.max(0, (stock.total ?? nextItems.length) - removed),
          });
        }
      }
      markQueryCacheStale("inventory:premium");
      markQueryCacheStale("inventory:history");
      noteLocalDomainMutation(["inventory"]);
      const grantId = [...redeemedIds][0];
      showToast(
        t.withdrawToast_submitted,
        "success",
        3200,
        `premium-redeem-submitted:${grantId || months}`,
        false,
      );
      setConfirmOpen(false);
      router.replace("/inventory/premium");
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
    t.withdrawToast_submitted,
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
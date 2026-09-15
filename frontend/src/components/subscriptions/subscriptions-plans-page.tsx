"use client";

import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast, showRiskReviewToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { useSubscriptionsMe } from "@/lib/hooks/use-subscriptions-me";
import { dictionaries } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";
import { markQueryCacheStale } from "@/lib/query-cache";
import { newIdempotencyKey } from "@/lib/orders";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import {
  localizedPlanCopy,
  type SubscriptionOrder,
  type SubscriptionPlan,
  type SubscriptionPlansResponse,
} from "@/lib/subscriptions";

function PlanListSkeleton() {
  return (
    <div className="flex flex-col gap-2">
      {Array.from({ length: 3 }, (_, i) => (
        <Skeleton key={i} className="h-[88px] w-full rounded-[16px]" />
      ))}
    </div>
  );
}

export function SubscriptionsPlansPage() {
  const { locale, publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const { data: me, loading: meLoading } = useSubscriptionsMe();
  const [selected, setSelected] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const plansFetcher = useCallback(
    () => apiFetch<SubscriptionPlansResponse>("/subscriptions/plans"),
    [],
  );
  const { data: plansData, loading: plansLoading, error: plansError } = useCachedQuery(
    "subscriptions:plans",
    plansFetcher,
    { staleMs: 120_000 },
  );

  const plans = plansData?.items ?? [];
  const loading = (meLoading && !me) || (plansLoading && !plansData);

  usePageOnboardingReady("/subscriptions", !loading, { emptyList: plans.length === 0 });

  useEffect(() => {
    if (plansError) showApiErrorToast(plansError, locale);
  }, [plansError, locale]);

  useEffect(() => {
    if (me?.active) {
      router.replace("/profile");
    }
  }, [me?.active, router]);

  useEffect(() => {
    if (!selected && plans.length > 0) {
      setSelected(plans[0]!.code);
    }
  }, [plans, selected]);

  const paymentMethods = resolvePaymentMethods(publicConfig);
  const openSubPaySheet = useCallback(
    (order: SubscriptionOrder) => {
      const amount = order.payment?.amount_to_pay || order.amount_fiat || "";
      const currency = order.payment?.fiat_currency || order.fiat_currency || "UZS";
      void startPayFlow(
        {
          kind: "subscription",
          id: order.id,
          amount: String(amount),
          currency: String(currency),
          payPath: `/subscriptions/orders/${order.id}/pay`,
        },
        paymentMethods,
        (path) => router.push(path),
      ).catch((error) => showApiErrorToast(error, locale));
    },
    [locale, paymentMethods, router],
  );

  const onContinue = useCallback(async () => {
    if (!selected || submitting) return;
    const pending = me?.pending_order;
    if (pending?.id && pending.plan_code === selected) {
      openSubPaySheet(pending);
      return;
    }
    setSubmitting(true);
    try {
      const order = await apiFetch<SubscriptionOrder>("/subscriptions/orders", {
        method: "POST",
        body: JSON.stringify({
          plan_code: selected,
          idempotency_key: newIdempotencyKey(),
        }),
      });
      noteLocalDomainMutation(["subscriptions"]);
      markQueryCacheStale("subscriptions:");
      markQueryCacheStale("gifts:");
      if (order.risk_review || order.meta_safe?.risk_review) {
        showRiskReviewToast(locale, "generic", order.id);
      }
      openSubPaySheet(order);
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setSubmitting(false);
    }
  }, [selected, submitting, me?.pending_order, openSubPaySheet, locale]);

  useBottomCta({
    enabled: !me?.active && plans.length > 0,
    label: t.subscriptionContinue,
    disabled: !selected || submitting || loading,
    loading: submitting,
    onClick: () => {
      void onContinue();
    },
  });

  return (
    <PageContainer className="flex flex-col gap-[var(--space-section)]">
      {loading ? (
        <PlanListSkeleton />
      ) : (
        <div className="flex flex-col gap-2" role="radiogroup" aria-label={t.subscriptionTitle} data-onboard="subscriptions-plans">
          {plans.map((plan) => (
            <PlanOption
              key={plan.code}
              plan={plan}
              selected={selected === plan.code}
              onSelect={() => setSelected(plan.code)}
              locale={locale}
              currencyId={currencyId}
              fxRates={publicConfig}
            />
          ))}
        </div>
      )}
    </PageContainer>
  );
}

function PlanOption({
  plan,
  selected,
  onSelect,
  locale,
  currencyId,
  fxRates,
}: {
  plan: SubscriptionPlan;
  selected: boolean;
  onSelect: () => void;
  locale: "en" | "ru" | "uz";
  currencyId: AppCurrencyId;
  fxRates: { usd_uzs_rate?: string; usd_rub_rate?: string } | null;
}) {
  const t = dictionaries[locale];
  const { title, description } = localizedPlanCopy(locale, plan);
  const price = formatUzsAsDisplay(plan.price_uzs, currencyId, fxRates);

  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cn(
        "flex w-full items-center gap-3 rounded-[16px] bg-surface px-4 py-4 text-left",
        "transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        selected ? "ring-2 ring-primary" : "hover:bg-surface-hover",
      )}
    >
      <span
        className={cn(
          "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2",
          selected ? "border-primary" : "border-muted-foreground/40",
        )}
        aria-hidden
      >
        {selected ? <span className="h-2.5 w-2.5 rounded-full bg-primary" /> : null}
      </span>
      <div className="flex flex-1 flex-col">
        <span className="text-sm font-semibold text-foreground">{title}</span>

        {description ? (
          <span className="mt-1 block pr-2 text-xs text-muted-foreground">{description}</span>
        ) : null}
      </div>
      <span className="shrink-0 text-right">
        <span className="block text-xs font-semibold tabular-nums text-foreground">
          {price}{" "}
          <span className="inline-block text-xs font-medium text-muted-foreground">
            {t.subscriptionPerMonth}
          </span>
        </span>
      </span>
    </button>
  );
}

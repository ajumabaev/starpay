"use client";

import { useParams } from "next/navigation";
import { useEffect, useMemo, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { CrownIcon } from "@/components/icons/crown-icon";
import { PageContainer } from "@/components/layout/page-section";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import { copyWithFeedback } from "@/lib/copy";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { shortUsername } from "@/lib/format";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import {
  clearInventoryPremiumSuccessSnapshot,
  peekInventoryPremiumSuccessSnapshot,
} from "@/lib/inventory-premium-success-store";
import { PREMIUM_MONTHS } from "@/components/home/buy-premium-form";

const VALID_MONTHS = new Set<number>(PREMIUM_MONTHS);

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-4">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="min-w-0 break-all text-right text-xs font-semibold text-foreground">
        {value}
      </span>
    </div>
  );
}

export default function InventoryPremiumWithdrawSuccessPage() {
  const params = useParams<{ months: string }>();
  const months = Number(params?.months);
  const monthsValid = VALID_MONTHS.has(months);
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();

  const snapshot = useMemo(() => peekInventoryPremiumSuccessSnapshot(), []);
  const ready =
    monthsValid && snapshot != null && snapshot.premium_months === months;

  usePageHeaderTitle(t.inventoryPremiumSuccessHeader, { loading: false });

  useEffect(() => {
    if (!ready) {
      router.replace("/inventory/premium");
      return;
    }
    return () => {
      clearInventoryPremiumSuccessSnapshot();
    };
  }, [ready, router]);

  if (!ready || !snapshot) return null;

  const recipient = snapshot.recipient.replace(/^@/, "");
  const periodLabel = premiumPeriodLabel(t, months);
  const sentAt = snapshot.completed_at;

  return (
    <PageContainer className="flex flex-1 flex-col justify-center gap-[var(--space-section)]">
      <div className="flex flex-col gap-6 pb-4">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <CrownIcon className="h-9 w-9" color="currentColor" />
          </span>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            {t.inventoryPremiumSuccessTitle}
          </h1>
        </div>

        <div className="divide-y divide-border-subtle rounded-[12px] bg-surface px-3">
          <DetailRow
            label={t.spendGiftSentAt}
            value={sentAt ? formatDateTimeNoSeconds(sentAt, locale, user?.timezone) : "—"}
          />
          <DetailRow
            label={t.recipient}
            value={
              recipient ? (
                <button
                  type="button"
                  className="text-right text-xs text-primary hover:underline"
                  onClick={() => copyWithFeedback(recipient, t.copied, t.actionFailed)}
                  aria-label={t.recipient}
                  title={recipient}
                >
                  {shortUsername(recipient)}
                </button>
              ) : (
                "—"
              )
            }
          />
          <DetailRow label={t.period} value={periodLabel} />
        </div>
      </div>
    </PageContainer>
  );
}
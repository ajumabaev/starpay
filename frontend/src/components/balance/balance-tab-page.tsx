"use client";

import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  BalanceLedgerCard,
  BalanceLedgerDetailSheet,
} from "@/components/balance/balance-ledger-card";
import { PendingBalanceTopupCard } from "@/components/balance/pending-balance-topup-card";
import { StarsMark } from "@/components/icons/stars-mark";
import { LocalizedLink } from "@/components/ui/localized-link";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { UnderlineTabNav } from "@/components/ui/underline-tab-nav";
import { Skeleton } from "@/components/ui/skeleton";
import { showApiErrorToast } from "@/lib/api-errors";
import { fetchRewardLedger, type RewardLedgerEntry } from "@/lib/balance";
import { isBalanceTopupAwaitingPayment } from "@/lib/balance-topup-ui";
import { cn } from "@/lib/cn";
import { REWARDS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { formatCrypto } from "@/lib/format";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { dictionaries } from "@/lib/i18n";

export type BalanceHistoryTab = "all" | "incoming" | "outgoing";

const TABS: {
  id: BalanceHistoryTab;
  href: string;
  entryType: "" | "credit" | "debit";
  labelKey: "balanceTabAll" | "balanceTabIncoming" | "balanceTabOutgoing";
  emptyKey: "balanceEmptyAll" | "balanceEmptyIncoming" | "balanceEmptyOutgoing";
}[] = [
  {
    id: "all",
    href: "/balance",
    entryType: "",
    labelKey: "balanceTabAll",
    emptyKey: "balanceEmptyAll",
  },
  {
    id: "incoming",
    href: "/balance/incoming",
    entryType: "credit",
    labelKey: "balanceTabIncoming",
    emptyKey: "balanceEmptyIncoming",
  },
  {
    id: "outgoing",
    href: "/balance/outgoing",
    entryType: "debit",
    labelKey: "balanceTabOutgoing",
    emptyKey: "balanceEmptyOutgoing",
  },
];

export function BalanceTabPage({ tab }: { tab: BalanceHistoryTab }) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const active = TABS.find((row) => row.id === tab) || TABS[0];
  const { data: rewards, loading: balanceLoading, reload: reloadRewards } = useRewardsBalance();
  const available = rewards?.available ?? "0";
  const pendingTopup = isBalanceTopupAwaitingPayment(rewards?.pending_topup)
    ? rewards?.pending_topup ?? null
    : null;
  const [selectedEntry, setSelectedEntry] = useState<RewardLedgerEntry | null>(null);

  const ledger = useInfinitePagedQuery<RewardLedgerEntry>({
    key: `balance:ledger:${active.entryType || "all"}`,
    pageSize: 20,
    fetchPage: async (page, pageSize) => {
      const res = await fetchRewardLedger({
        page,
        pageSize,
        entryType: active.entryType || undefined,
      });
      return { items: res.items, total: res.total };
    },
    getItemId: (item) => item.id,
  });

  useDomainEventReload(REWARDS_DOMAIN_EVENTS, ledger.reload, {
    scope: "rewards",
    debounceMs: 250,
    invalidatePrefix: "balance:ledger:",
  });

  useEffect(() => {
    if (ledger.error) showApiErrorToast(ledger.error, locale);
  }, [ledger.error, locale]);

  const pageReady = !balanceLoading && !ledger.loading;
  usePageOnboardingReady(active.href, pageReady);

  return (
    <div className="flex flex-1 flex-col">
      <section className="mx-auto w-full max-w-[var(--content-max-width)] px-[var(--space-page-x)] pb-9 pt-[calc(var(--space-page-y)+0.75rem)]">
        <div className="flex flex-col items-center gap-2" data-onboard="balance-total">
          {balanceLoading && !rewards ? (
            <>
              <Skeleton className="h-9 w-36 rounded-full" />
              <Skeleton className="h-3 w-24 rounded-full" />
            </>
          ) : (
            <>
              <p className="flex items-center gap-2 text-3xl font-semibold tabular-nums tracking-tight text-foreground">
                <span>{formatCrypto(available)}</span>
                <StarsMark className="h-7 w-7" />
              </p>
              <p className="text-xs font-medium text-muted-foreground">{t.balanceYourBalance}</p>
            </>
          )}
        </div>

        <div className="mt-5 grid grid-cols-2 gap-2.5" data-onboard="balance-actions">
          <LocalizedLink
            href="/balance/topup"
            prefetch
            className={cn(
              "flex h-11 items-center justify-center rounded-full bg-primary",
              "text-sm font-semibold text-primary-foreground transition hover:bg-primary-hover",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            {t.balanceTopUp}
          </LocalizedLink>
          <LocalizedLink
            href="/rewards/withdraw"
            prefetch
            className={cn(
              "flex h-11 items-center justify-center rounded-full bg-surface-elevated",
              "text-sm font-semibold text-foreground transition hover:bg-surface-hover",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            {t.balanceWithdraw}
          </LocalizedLink>
        </div>

        {pendingTopup ? (
          <div className="mt-5 w-full" data-onboard="balance-pending-topup">
            <PendingBalanceTopupCard
              topup={pendingTopup}
              compact
              onChanged={() => void reloadRewards()}
            />
          </div>
        ) : null}
      </section>

      <div className="h-3 w-full shrink-0 bg-surface" role="separator" aria-hidden />

      <section className="mx-auto flex w-full max-w-[var(--content-max-width)] flex-1 flex-col gap-3 px-[var(--space-page-x)] pb-[var(--space-page-y)] pt-4">
        <div data-onboard="balance-history-tabs">
          <UnderlineTabNav
            ariaLabel={t.balanceHistory}
            activeId={active.id}
            items={TABS.map((row) => ({
              id: row.id,
              href: row.href,
              label: t[row.labelKey],
            }))}
          />
        </div>

        {ledger.loading && ledger.items.length === 0 ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-[72px] w-full rounded-full" />
            ))}
          </div>
        ) : ledger.items.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">{t[active.emptyKey]}</p>
        ) : (
          <div className="relative flex flex-col gap-2">
            {ledger.items.map((entry) => (
              <BalanceLedgerCard
                key={entry.id}
                entry={entry}
                t={t}
                locale={locale}
                onOpen={() => setSelectedEntry(entry)}
              />
            ))}
            <InfiniteScrollAnchor ref={ledger.sentinelRef} active={ledger.hasMore} />
          </div>
        )}
      </section>

      <BalanceLedgerDetailSheet
        entry={selectedEntry}
        open={selectedEntry != null}
        onClose={() => setSelectedEntry(null)}
        t={t}
        locale={locale}
      />
    </div>
  );
}

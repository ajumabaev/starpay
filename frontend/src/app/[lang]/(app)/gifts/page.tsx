"use client";

import { Gift } from "@phosphor-icons/react";
import { useCallback, useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { LocalizedLink } from "@/components/ui/localized-link";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { type TelegramGift } from "@/lib/gifts";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import { dictionaries } from "@/lib/i18n";
import { giftsListCacheKey } from "@/lib/quote-cache";

const GIFTS_PAGE_SIZE = 12;

export default function GiftsPage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];

  const fetchPage = useCallback(
    async (page: number, pageSize: number) => {
      const data = await apiFetch<{ items: TelegramGift[]; total: number }>(
        `/gifts?locale=${encodeURIComponent(locale)}&page=${page}&page_size=${pageSize}`,
      );
      return { items: data.items ?? [], total: Number(data.total) || 0 };
    },
    [locale],
  );

  const { items, loading, loadingMore, hasMore, error, sentinelRef } = useInfinitePagedQuery<TelegramGift>({
    key: giftsListCacheKey(locale, user?.id),
    pageSize: GIFTS_PAGE_SIZE,
    fetchPage,
    getItemId: (g) => g.gift_id,
  });

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      {loading && items.length === 0 ? (
        <div className="grid grid-cols-2 gap-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-[5/6] w-full rounded-[14px]" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Gift size={34} weight="fill" />
          </span>
          <p className="text-center text-sm text-muted-foreground">{t.giftsEmpty}</p>
        </div>
      ) : (
        <div className="relative grid grid-cols-2 gap-3">
          {items.map((gift) => (
            <GiftCard key={gift.gift_id} gift={gift} />
          ))}
          {loadingMore ? (
            <>
              <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
              <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
            </>
          ) : null}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        </div>
      )}
    </PageContainer>
  );
}

function GiftCard({ gift }: { gift: TelegramGift }) {
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const thumb = ensureHttpsMediaUrl(gift.thumb_url || gift.preview_url);
  // amount_fiat is post-discount; no badge on the list (detail shows -N%).
  const price =
    gift.amount_fiat != null
      ? formatUzsAsDisplay(gift.amount_fiat, currencyId, publicConfig)
      : null;

  return (
    <LocalizedLink
      href={`/gifts/${encodeURIComponent(gift.gift_id)}`}
      prefetch
      className={cn(
        "flex aspect-[5/6] flex-col items-center justify-center gap-2 rounded-[14px] bg-surface p-3",
        "transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <div className="flex flex-1 items-center justify-center">
        {thumb ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={thumb} alt="" className="h-20 w-20 object-contain" />
        ) : (
          <Gift size={40} className="text-muted-foreground" aria-hidden />
        )}
      </div>
      <div className="flex w-full flex-col items-center gap-0.5 text-center">
        <span className="w-full truncate text-xs font-medium text-muted-foreground">
          {gift.title || gift.gift_id}
        </span>
        {price ? (
          <span className="text-sm font-semibold tabular-nums text-foreground">{price}</span>
        ) : (
          <Skeleton className="h-4 w-16" />
        )}
      </div>
    </LocalizedLink>
  );
}

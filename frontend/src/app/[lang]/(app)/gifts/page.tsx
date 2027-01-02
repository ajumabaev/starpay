"use client";

import { Gift } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { LocalizedLink } from "@/components/ui/localized-link";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import {
  consumeGiftsListReturnPending,
  giftCatalogAnchorId,
  isGiftsListReturnPending,
  markGiftsListReturnPending,
  readGiftsListScroll,
  restoreGiftsListScroll,
  saveGiftsListScroll,
} from "@/lib/gifts-scroll";
import { type TelegramGift } from "@/lib/gifts";
import type { Locale } from "@/lib/i18n";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { giftsListCacheKey } from "@/lib/quote-cache";
import { seedGiftDetailCache } from "@/lib/warm-app-data";
import { warmImageUrl, warmImageUrls, warmLottieUrl } from "@/lib/warm-media";

const GIFTS_PAGE_SIZE = 12;
const GIFTS_WARM_LIMIT = 24;

export default function GiftsPage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const [scrollReady, setScrollReady] = useState(() => !isGiftsListReturnPending());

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
    staleMs: 90_000,
    refetchOnMount: false,
    loadMoreEnabled: scrollReady,
    fetchPage,
    getItemId: (g) => g.gift_id,
  });

  // Remount after detail: restore once rows exist (anchor + pixel).
  useLayoutEffect(() => {
    if (!isGiftsListReturnPending()) {
      if (!scrollReady) setScrollReady(true);
      return;
    }
    if (loading && items.length === 0) return;

    const saved = readGiftsListScroll();
    consumeGiftsListReturnPending();

    if (!saved || (saved.windowY <= 0 && saved.mainY <= 0 && !saved.anchorId)) {
      setScrollReady(true);
      return;
    }

    restoreGiftsListScroll(saved);
    const done = window.setTimeout(() => setScrollReady(true), 600);
    return () => window.clearTimeout(done);
    // Boolean length: ignore loadMore growth so we don't re-enter mid-restore.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restore once list is paintable
  }, [items.length > 0, loading]);

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  const listReady = scrollReady && !loading;
  usePageOnboardingReady("/gifts", listReady, { emptyList: listReady && items.length === 0 });

  useEffect(() => {
    if (!items.length) return;
    warmImageUrls(
      items.map((g) => g.thumb_url || g.preview_url),
      GIFTS_WARM_LIMIT,
    );
  }, [items]);

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      {loading && items.length === 0 ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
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
        <div className="relative">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
            {items.map((gift, index) => (
              <GiftCard
                key={gift.gift_id}
                gift={gift}
                locale={locale}
                userId={user?.id}
                onboard={index === 0}
              />
            ))}
            {loadingMore ? (
              <>
                <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
                <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
              </>
            ) : null}
          </div>
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        </div>
      )}
    </PageContainer>
  );
}

function GiftCard({
  gift,
  locale,
  userId,
  onboard = false,
}: {
  gift: TelegramGift;
  locale: Locale;
  userId?: number | null;
  onboard?: boolean;
}) {
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const thumb = ensureHttpsMediaUrl(gift.thumb_url) || ensureHttpsMediaUrl(gift.preview_url) || "";
  const preview = ensureHttpsMediaUrl(gift.preview_url) || thumb;
  // thumb ≈ 128px, preview = 512px — the browser picks per card size and screen density.
  const imageSrcSet = thumb && preview && thumb !== preview ? `${thumb} 128w, ${preview} 512w` : undefined;
  const animated = gift.animated_url || "";
  const anchorId = giftCatalogAnchorId(String(gift.gift_id));
  // amount_fiat is post-discount; no badge on the list (detail shows -N%).
  const price =
    gift.amount_fiat != null
      ? formatUzsAsDisplay(gift.amount_fiat, currencyId, publicConfig, locale)
      : null;

  const warmDetail = () => {
    saveGiftsListScroll(anchorId);
    warmImageUrl(thumb);
    warmImageUrl(gift.preview_url);
    if (gift.is_animated && animated) warmLottieUrl(animated);
    seedGiftDetailCache(gift, { locale, userId });
  };

  return (
    <LocalizedLink
      id={anchorId}
      href={`/gifts/${encodeURIComponent(gift.gift_id)}`}
      prefetch
      data-onboard={onboard ? "gifts-card" : undefined}
      onPointerEnter={warmDetail}
      onFocus={warmDetail}
      onClick={() => {
        saveGiftsListScroll(anchorId);
        markGiftsListReturnPending();
      }}
      className={cn(
        "flex aspect-[5/6] flex-col items-center justify-center gap-2 rounded-[14px] bg-surface p-3 lg:gap-3 lg:p-4",
        "transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <div className="flex min-h-0 w-full flex-1 items-center justify-center">
        <CatalogMediaImage
          src={preview}
          fallbackSrc={thumb}
          srcSet={imageSrcSet}
          sizes="(min-width: 1024px) 170px, 34vw"
          variant="gift"
          fit="contain"
          surface={false}
          className="aspect-square h-auto w-[68%] rounded-lg bg-transparent"
          loading="lazy"
        />
      </div>
      <div className="flex w-full flex-col items-center gap-0.5 text-center lg:gap-1">
        <span className="w-full truncate text-xs font-medium text-muted-foreground lg:text-sm">
          {gift.title || gift.gift_id}
        </span>
        {price ? (
          <span className="text-sm font-semibold tabular-nums text-foreground lg:text-base">{price}</span>
        ) : (
          <Skeleton className="h-4 w-16 lg:h-5 lg:w-20" />
        )}
      </div>
    </LocalizedLink>
  );
}

"use client";

import { CaretLeft, CaretRight, Gift } from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { warmImageUrl } from "@/lib/warm-media";
import { formatSpendThresholdAsDisplay, formatUsdAsDisplay } from "@/lib/fx-display";
import { giftDisplayTitle } from "@/lib/gifts";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useSpendGifts } from "@/lib/hooks/use-spend-gifts";
import { dictionaries } from "@/lib/i18n";

function SpendGiftIconBox() {
  return (
    <span
      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
      aria-hidden
    >
      <Gift size={22} weight="fill" />
    </span>
  );
}

export function HomeSpendGiftsCarousel({ className }: { className?: string }) {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const { currencyId } = useAppCurrency();
  const { data, loading, visible } = useSpendGifts();
  const [index, setIndex] = useState(0);

  const items = useMemo(() => {
    const rows = (data?.items ?? []).filter((item) => Boolean(item?.id && item?.gift));
    // Lowest threshold first (API already orders this way; keep FE stable).
    return [...rows].sort((a, b) => {
      const ta = Number(a.threshold_usd) || 0;
      const tb = Number(b.threshold_usd) || 0;
      if (ta !== tb) return ta - tb;
      return (a.sort_order ?? 0) - (b.sort_order ?? 0);
    });
  }, [data?.items]);
  const safeIndex = items.length ? Math.min(index, items.length - 1) : 0;
  const current = items[safeIndex] ?? null;
  const showNav = items.length > 1;

  const spentLabel = useMemo(() => {
    if (!current) return "";
    return formatUsdAsDisplay(current.spent_usd, currencyId, publicConfig, locale);
  }, [currencyId, current, locale, publicConfig]);

  const thresholdLabel = useMemo(() => {
    if (!current) return "";
    return formatSpendThresholdAsDisplay(
      current.threshold_usd,
      current.threshold_uzs,
      currencyId,
      publicConfig,
      locale,
    );
  }, [currencyId, current, locale, publicConfig]);

  const thumb = ensureHttpsMediaUrl(current?.gift?.thumb_url);
  const preview = ensureHttpsMediaUrl(current?.gift?.preview_url) || thumb;
  const imageSrc = preview || thumb;

  useEffect(() => {
    if (!imageSrc) return;
    warmImageUrl(imageSrc);
    if (thumb && thumb !== imageSrc) warmImageUrl(thumb);
  }, [imageSrc, thumb]);

  const awaitingFirstPayload = loading && items.length === 0;

  if (!visible) return null;
  // Hide only when we know there are no tiers (not during the first fetch).
  if (!loading && items.length === 0) return null;

  const title = awaitingFirstPayload
    ? t.homeSpendGiftsLoadingTitle
    : current
      ? giftDisplayTitle(current.gift, locale)
      : t.homeSpendGiftsLoadingTitle;

  return (
    <section
      className={cn(
        "flex flex-col rounded-[14px] bg-surface p-4 lg:min-h-0 lg:flex-1 lg:p-5",
        className,
      )}
      data-onboard="home-spend-gifts"
      aria-busy={awaitingFirstPayload || undefined}
    >
      <div className="flex items-center gap-3">
        {imageSrc ? (
          <CatalogMediaImage
            src={imageSrc}
            fallbackSrc={thumb && thumb !== imageSrc ? thumb : undefined}
            variant="gift"
            fit="contain"
            className="h-11 w-11 shrink-0 rounded-full bg-surface-elevated text-primary"
            imgClassName="p-1.5"
            priority
            loading="eager"
            fallback={<Gift size={22} weight="fill" className="text-primary" aria-hidden />}
            surface={false}
          />
        ) : (
          <SpendGiftIconBox />
        )}
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-foreground">{title}</p>
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
            {t.homeSpendGiftsHint}
          </p>
        </div>
        {showNav ? (
          <div className="flex shrink-0 gap-1">
            <button
              type="button"
              aria-label="Previous"
              disabled={safeIndex <= 0}
              onClick={() => setIndex((i) => Math.max(0, i - 1))}
              className={cn(
                "flex h-9 w-9 items-center justify-center rounded-full bg-surface-elevated",
                "text-foreground transition hover:bg-surface-hover",
                "disabled:pointer-events-none disabled:opacity-40",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              <CaretLeft size={18} weight="bold" />
            </button>
            <button
              type="button"
              aria-label="Next"
              disabled={safeIndex >= items.length - 1}
              onClick={() => setIndex((i) => Math.min(items.length - 1, i + 1))}
              className={cn(
                "flex h-9 w-9 items-center justify-center rounded-full bg-surface-elevated",
                "text-foreground transition hover:bg-surface-hover",
                "disabled:pointer-events-none disabled:opacity-40",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              <CaretRight size={18} weight="bold" />
            </button>
          </div>
        ) : null}
      </div>

      <div className="mt-4 flex flex-1 flex-col lg:mt-3">
        <div className="h-1.5 overflow-hidden rounded-full bg-surface-elevated lg:h-3">
          {awaitingFirstPayload ? (
            <Skeleton className="h-full w-full rounded-full" />
          ) : (
            <div
              className="h-full rounded-full bg-primary transition-[width]"
              style={{ width: `${Math.round((current?.progress ?? 0) * 100)}%` }}
            />
          )}
        </div>
        <div className="mt-2 flex min-h-[1rem] items-center justify-between gap-2 text-[11px] tabular-nums text-muted-foreground lg:mt-2.5 lg:min-h-[1.125rem] lg:text-xs lg:font-medium">
          {!awaitingFirstPayload ? (
            <>
              <span className="min-w-0 truncate">{spentLabel}</span>
              <span className="shrink-0">{thresholdLabel}</span>
            </>
          ) : null}
        </div>
      </div>
    </section>
  );
}

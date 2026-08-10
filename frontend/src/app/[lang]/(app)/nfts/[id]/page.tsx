"use client";

import { TelegramLogo } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { GiftAnimation } from "@/components/gifts/gift-animation";
import { PageContainer } from "@/components/layout/page-section";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { dictionaries } from "@/lib/i18n";
import {
  extractImageEdgeColor,
  HERO_FALLBACK_BG,
  peekCachedEdgeColor,
  peekCachedEdgeColorForKey,
} from "@/lib/image-edge-color";
import {
  type NftListing,
  nftLottieProxyUrl,
  nftPreviewProxyUrl,
  nftRouteId,
} from "@/lib/nfts";
import { formatDiscountBadge, newIdempotencyKey, type Order } from "@/lib/orders";
import { openTelegramContactLink } from "@/lib/telegram-channel";
import { showToast } from "@/lib/toast-store";
import { warmImageUrl, warmLottieUrl } from "@/lib/warm-media";

/** Prefer color-first; don't block media forever if thumb is slow. */
const HERO_COLOR_WAIT_MS = 320;

function initialHeroColor(slug: string): string | null {
  const fromKey = peekCachedEdgeColorForKey(slug);
  if (fromKey && fromKey !== HERO_FALLBACK_BG) return fromKey;
  const thumb = slug ? nftPreviewProxyUrl(slug, { size: "medium" }) : "";
  const fromUrl = peekCachedEdgeColor(thumb);
  if (fromUrl && fromUrl !== HERO_FALLBACK_BG) return fromUrl;
  return null;
}

export default function NftDetailPage() {
  const params = useParams<{ id: string }>();
  const slug = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, publicConfig, user } = useAuth();
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const heroRef = useRef<HTMLDivElement>(null);
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [submitting, setSubmitting] = useState(false);
  const [forceError, setForceError] = useState(false);
  const [extractedBg, setExtractedBg] = useState<string | null>(() => initialHeroColor(slug));
  const [heroColorReady, setHeroColorReady] = useState(() => Boolean(initialHeroColor(slug)));
  // 0 until first layout measure — avoids preview@300 → lottie@measured size jump.
  const [mediaSize, setMediaSize] = useState(0);

  const fetcher = useCallback(() => {
    if (!slug) return Promise.reject(new Error("missing nft"));
    return apiFetch<NftListing>(`/nfts/${encodeURIComponent(slug)}`);
  }, [slug]);

  const { data: nft, loading, error } = useCachedQuery<NftListing>(
    slug ? `nfts:detail:${slug}:${priceUserKey}` : null,
    fetcher,
    { staleMs: 90_000 },
  );

  const routeSlug = nft ? nftRouteId(nft) || slug : slug;
  // Proxy-first — Telegram WebView blocks nft.fragment.com.
  const cdnPreview = (nft?.preview_url || nft?.image_url || nft?.thumb_url || "").trim();
  const cdnAnimated = (nft?.animated_url || nft?.lottie_url || "").trim();
  const proxyLarge = routeSlug ? nftPreviewProxyUrl(routeSlug, { size: "large" }) : "";
  const proxyThumb = routeSlug ? nftPreviewProxyUrl(routeSlug, { size: "medium" }) : "";
  const proxyAnimated = routeSlug ? nftLottieProxyUrl(routeSlug) : "";
  // Animated: medium under Lottie (usually cached from list). Static: large.
  const useLargePreview = Boolean(nft && !nft.is_animated);
  const previewUrl = (useLargePreview ? proxyLarge : proxyThumb) || proxyLarge || cdnPreview;
  const animatedUrl = proxyAnimated || cdnAnimated;
  const colorSampleUrl = proxyThumb || previewUrl;

  const heroBg = extractedBg ?? HERO_FALLBACK_BG;

  useEffect(() => {
    const cached = initialHeroColor(slug);
    if (cached) {
      setExtractedBg(cached);
      setHeroColorReady(true);
      return;
    }
    setHeroColorReady(false);
    setExtractedBg(null);
  }, [slug]);

  useEffect(() => {
    if (!previewUrl && !animatedUrl) return;
    warmImageUrl(proxyThumb || colorSampleUrl);
    warmImageUrl(previewUrl);
    if (cdnPreview && cdnPreview !== previewUrl) warmImageUrl(cdnPreview);
    warmLottieUrl(animatedUrl);
    if (cdnAnimated && cdnAnimated !== animatedUrl) warmLottieUrl(cdnAnimated);
  }, [animatedUrl, cdnAnimated, cdnPreview, colorSampleUrl, previewUrl, proxyThumb]);

  useLayoutEffect(() => {
    const el = heroRef.current;
    if (!el) return;
    const apply = (width: number, height: number) => {
      const next = Math.max(220, Math.round(Math.min(width, height) * 0.9));
      setMediaSize((prev) => {
        // Keyboard / visualViewport shrink must not rescale the NFT media.
        if (prev > 0 && next < prev) return prev;
        return prev === next ? prev : next;
      });
    };
    apply(el.clientWidth, el.clientHeight);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect;
      if (!box) return;
      apply(box.width, box.height);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [Boolean(nft)]);

  useEffect(() => {
    if (!colorSampleUrl) {
      if (!extractedBg) setHeroColorReady(true);
      return;
    }

    const cached =
      peekCachedEdgeColorForKey(routeSlug || slug) || peekCachedEdgeColor(colorSampleUrl);
    if (cached) {
      setExtractedBg(cached === HERO_FALLBACK_BG ? null : cached);
      setHeroColorReady(true);
      return;
    }

    let cancelled = false;
    if (!extractedBg) setHeroColorReady(false);
    const timeout = window.setTimeout(() => {
      if (!cancelled) setHeroColorReady(true);
    }, HERO_COLOR_WAIT_MS);

    void extractImageEdgeColor(colorSampleUrl, { key: routeSlug || slug }).then((color) => {
      if (cancelled) return;
      setExtractedBg(color === HERO_FALLBACK_BG ? null : color);
      setHeroColorReady(true);
      window.clearTimeout(timeout);
    });

    return () => {
      cancelled = true;
      window.clearTimeout(timeout);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- extractedBg init only gates first paint
  }, [colorSampleUrl, routeSlug, slug]);

  useEffect(() => {
    if (!slug) {
      router.replace("/nfts");
      return;
    }
    if (isNotFoundError(error) || (!loading && !nft && error)) {
      showApiErrorToast(error, locale);
      router.replace("/nfts");
    }
  }, [slug, error, loading, locale, nft, router]);

  usePageHeaderTitle(nft?.name ?? null, {
    loading: Boolean(slug) && !nft && loading,
  });

  const price =
    nft?.amount_fiat != null
      ? formatUzsAsDisplay(nft.amount_fiat, currencyId, publicConfig)
      : null;
  const hasPrice = nft?.amount_fiat != null && String(nft.amount_fiat).length > 0;
  const discountBadge = formatDiscountBadge(nft?.subscription_discount_percent);
  const canPurchase = Boolean(nft?.purchase_available);
  const canBuy =
    canPurchase && recipient.valid && !recipient.checking && !!nft && hasPrice && !submitting;

  const attrRows = useMemo(() => {
    if (!nft) return [];
    const rows: { label: string; value: string }[] = [];
    if (nft.collection_name) {
      rows.push({ label: t.nftAttrCollection, value: nft.collection_name });
    }
    if (nft.model) rows.push({ label: t.nftAttrModel, value: nft.model });
    if (nft.backdrop) rows.push({ label: t.nftAttrBackdrop, value: nft.backdrop });
    if (nft.symbol) rows.push({ label: t.nftAttrSymbol, value: nft.symbol });
    return rows;
  }, [nft, t.nftAttrBackdrop, t.nftAttrCollection, t.nftAttrModel, t.nftAttrSymbol]);

  const onBuy = useCallback(async () => {
    setForceError(true);
    recipientRef.current?.validate();
    if (!recipient.valid || !slug || submitting || !hasPrice || !canPurchase) return;
    setSubmitting(true);
    try {
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify({
          asset: "NFT",
          fiat_currency: "UZS",
          recipient: recipient.normalized,
          idempotency_key: newIdempotencyKey(),
          nft_slug: slug,
        }),
      });
      noteLocalDomainMutation(["orders", "home"]);
      showToast(t.orderCreated, "success");
      router.push(`/orders/${order.id}/success`);
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    canPurchase,
    hasPrice,
    locale,
    recipient.normalized,
    recipient.valid,
    router,
    slug,
    submitting,
    t.orderCreated,
  ]);

  useBottomCta({
    enabled: Boolean(nft),
    label: t.buyCta,
    disabled: !canBuy,
    loading: submitting,
    onClick: () => void onBuy(),
  });

  if (loading && !nft) {
    return (
      <PageContainer className="flex flex-col gap-4 !px-0 !py-0">
        <div
          className="aspect-square w-full"
          style={{ backgroundColor: extractedBg ?? HERO_FALLBACK_BG }}
        />
        <div className="flex flex-col gap-3 px-[var(--space-page-x)] py-[var(--space-page-y)]">
          <Skeleton className="h-12 w-full rounded-[16px]" />
          <Skeleton className="h-12 w-full rounded-[16px]" />
        </div>
      </PageContainer>
    );
  }

  if (!nft) return null;

  const telegramUrl = (nft.telegram_url || "").trim();

  return (
    <PageContainer className="flex flex-col gap-4 !px-0 !py-0">
      <div
        ref={heroRef}
        className={cn(
          "relative aspect-square w-full overflow-hidden",
          !extractedBg && "transition-colors duration-300",
        )}
        style={{ backgroundColor: heroBg }}
      >
        <div
          className={cn(
            "relative flex h-full flex-col items-center justify-center",
            "px-2 pb-16 pt-2",
          )}
        >
          <div className="relative">
            {heroColorReady && mediaSize > 0 ? (
              <GiftAnimation
                previewUrl={previewUrl}
                fallbackPreviewUrl={cdnPreview || undefined}
                animatedUrl={animatedUrl}
                fallbackAnimatedUrl={cdnAnimated || undefined}
                isAnimated={Boolean(nft.is_animated)}
                size={mediaSize}
                edgeFade
                variant="nft"
              />
            ) : null}
            {/* Extra soft blend into hero bg (works even if mask is harsh on some WebViews). */}
            <div
              className="pointer-events-none absolute inset-0"
              style={{
                background: `radial-gradient(ellipse 72% 72% at 50% 46%, transparent 40%, ${heroBg} 100%)`,
              }}
              aria-hidden
            />
          </div>
        </div>

        {/* Long soft dissolve hero → page (avoid a hard green/black cut). */}
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 z-[1] h-[48%]"
          style={{
            background:
              "linear-gradient(to top, var(--background) 0%, color-mix(in srgb, var(--background) 72%, transparent) 28%, color-mix(in srgb, var(--background) 28%, transparent) 58%, transparent 100%)",
          }}
          aria-hidden
        />

        {telegramUrl ? (
          <button
            type="button"
            onClick={() => openTelegramContactLink(telegramUrl)}
            className={cn(
              "absolute left-[var(--space-page-x)] top-3 z-10",
              "inline-flex h-10 w-10 items-center justify-center rounded-full",
              "bg-black/45 text-white backdrop-blur-sm",
              "transition hover:bg-black/55",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.nftOpenInTelegram}
          >
            <TelegramLogo size={22} weight="fill" aria-hidden />
          </button>
        ) : null}

        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-[2] flex justify-center px-4 pb-5">
          {price ? (
            <span
              className={cn(
                "rounded-full bg-black/45 px-3.5 py-1.5 text-white backdrop-blur-sm",
                "text-[18px] font-semibold tabular-nums leading-none",
              )}
            >
              {price}
            </span>
          ) : (
            <Skeleton className="h-8 w-28 rounded-full bg-black/45" />
          )}
        </div>

        {discountBadge ? (
          <span
            className={cn(
              "absolute bottom-3 right-[var(--space-page-x)] z-10 shrink-0 rounded-full bg-red-600 px-2 py-0.5",
              "text-[11px] font-semibold tabular-nums leading-none text-white",
            )}
          >
            {discountBadge}
          </span>
        ) : null}
      </div>

      <div className="flex flex-col gap-3 px-[var(--space-page-x)] pb-[var(--space-page-y)]">
        <RecipientUsernameField
          ref={recipientRef}
          asset="NFT"
          forceError={forceError}
          onStateChange={setRecipient}
        />

        {attrRows.length > 0 ? (
          <div className="overflow-hidden rounded-[16px] bg-surface">
            {attrRows.map((row, i) => (
              <div
                key={row.label}
                className={cn(
                  "flex items-center justify-between gap-3 px-4 py-3",
                  i > 0 && "border-t border-border/60",
                )}
              >
                <span className="text-[12.5px] text-muted-foreground">{row.label}</span>
                <span className="max-w-[60%] truncate text-right text-[12.5px] font-semibold text-foreground">
                  {row.value}
                </span>
              </div>
            ))}
          </div>
        ) : null}

        <Button type="button" className="sr-only" disabled={!canBuy} onClick={() => void onBuy()}>
          {t.buyCta}
        </Button>
      </div>
    </PageContainer>
  );
}

"use client";

import { TelegramLogo } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useParams, usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { GiftAnimation } from "@/components/gifts/gift-animation";
import { StarsMark } from "@/components/icons/stars-mark";
import { DesktopInlineCta } from "@/components/layout/desktop-inline-cta";
import { PageContainer } from "@/components/layout/page-section";
import { NftBuyConfirmSheet } from "@/components/nfts/nft-buy-confirm-sheet";
import { NftSellSheet } from "@/components/nfts/nft-sell-sheet";
import { NftUnlistConfirmSheet } from "@/components/nfts/nft-unlist-confirm-sheet";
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
import { publishLocalDomainEvent } from "@/lib/domain-events";
import { INVENTORY_DOMAIN_EVENTS, REWARD_BALANCE_CHANGED, noteLocalDomainMutation } from "@/lib/domain-sync";
import {
  notifyInventoryMutation,
  patchOwnedInventoryCaches,
  prependOwnedInventoryCaches,
  removeNftFromMarketplaceCaches,
  upsertNftInMarketplaceCaches,
} from "@/lib/inventory-sync";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import {
  extractImageEdgeColor,
  HERO_FALLBACK_BG,
  peekCachedEdgeColor,
  peekCachedEdgeColorForKey,
} from "@/lib/image-edge-color";
import {
  type NftListing,
  formatNftStarsPrice,
  nftLottieProxyUrl,
  nftPreviewProxyUrl,
  nftRouteId,
  nftStarsAmount,
} from "@/lib/nfts";
import { formatDiscountBadge, newIdempotencyKey, type Order } from "@/lib/orders";
import { invalidateQueryCache } from "@/lib/query-cache";
import { openTelegramContactLink } from "@/lib/telegram-channel";
import { showToast } from "@/lib/toast-store";
import { warmGiftRecipientValidate } from "@/lib/warm-gift-recipient";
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
  const pathname = usePathname();
  const slug = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, publicConfig, user, refreshMe } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const nftEnabled = Boolean(publicConfig?.nft_inventory_enabled);
  const inventoryDetail = pathname.includes("/inventory/");
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);

  useEffect(() => {
    if (nftEnabled) return;
    router.replace(inventoryDetail ? "/inventory/gifts" : "/gifts");
  }, [inventoryDetail, nftEnabled, router]);
  const heroRef = useRef<HTMLDivElement>(null);
  const desktopBrowser = useBrowserDesktopShell();
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [submitting, setSubmitting] = useState(false);
  const [buyConfirmOpen, setBuyConfirmOpen] = useState(false);
  const [unlistConfirmOpen, setUnlistConfirmOpen] = useState(false);
  const [priceOpen, setPriceOpen] = useState(false);
  const [inventoryAction, setInventoryAction] = useState(false);
  const [forceError, setForceError] = useState(false);
  const [extractedBg, setExtractedBg] = useState<string | null>(() => initialHeroColor(slug));
  const [heroColorReady, setHeroColorReady] = useState(() => Boolean(initialHeroColor(slug)));
  // 0 until first layout measure — avoids preview@300 → lottie@measured size jump.
  const [mediaSize, setMediaSize] = useState(0);

  const fetcher = useCallback(() => {
    if (!slug) return Promise.reject(new Error("missing nft"));
    const base = inventoryDetail ? "/inventory" : "/nfts";
    return apiFetch<NftListing>(`${base}/${encodeURIComponent(slug)}`);
  }, [inventoryDetail, slug]);

  const { data: nft, loading, error, mutate, reload } = useCachedQuery<NftListing>(
    slug ? `${inventoryDetail ? "inventory" : "nfts"}:detail:${slug}:${priceUserKey}` : null,
    fetcher,
    { staleMs: 90_000 },
  );

  useDomainEventReload(INVENTORY_DOMAIN_EVENTS, reload, {
    scope: "inventory",
    invalidatePrefix: inventoryDetail ? "inventory:" : "nfts:",
  });

  const routeSlug = nft ? nftRouteId(nft) || slug : slug;
  // Same-origin proxy only — never hit nft.fragment.com (no CORS / blocked in TG WebView).
  const proxyLarge = routeSlug ? nftPreviewProxyUrl(routeSlug, { size: "large" }) : "";
  const proxyThumb = routeSlug ? nftPreviewProxyUrl(routeSlug, { size: "medium" }) : "";
  const proxyAnimated = routeSlug ? nftLottieProxyUrl(routeSlug) : "";
  // Animated: medium under Lottie (usually cached from list). Static: large.
  const useLargePreview = Boolean(nft && !nft.is_animated);
  const previewUrl = (useLargePreview ? proxyLarge : proxyThumb) || proxyLarge;
  const animatedUrl = proxyAnimated;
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
    warmLottieUrl(animatedUrl);
  }, [animatedUrl, colorSampleUrl, previewUrl, proxyThumb]);

  useEffect(() => {
    if (!user || nft?.is_owner) return;
    if (publicConfig?.nft_inventory_enabled || nft?.list_price_stars) return;
    warmGiftRecipientValidate({ giftKind: "unique" });
  }, [user, nft?.is_owner, nft?.list_price_stars, publicConfig?.nft_inventory_enabled]);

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
      router.replace("/shop");
      return;
    }
    if (isNotFoundError(error) || (!loading && !nft && error)) {
      // Drop stale list/detail seeds so sold/delisted cards don't keep thrashing.
      invalidateQueryCache("nfts:");
      invalidateQueryCache("inventory:");
      // Unavailable NFT → same as app 404 (home).
      router.replace("/shop");
    }
  }, [slug, error, loading, nft, router]);

  usePageHeaderTitle(nft?.name ?? null, {
    loading: Boolean(slug) && !nft && loading,
  });

  usePageOnboardingReady(
    inventoryDetail ? "/inventory/detail" : "/nfts/detail",
    Boolean(nft),
  );

  const isOwner = Boolean(nft?.is_owner);
  const price = formatNftStarsPrice(nft);
  const hasPrice = nftStarsAmount(nft) != null;
  const discountBadge = formatDiscountBadge(nft?.subscription_discount_percent);
  const canPurchase = Boolean(nft?.purchase_available);
  const inventoryMarketplace = Boolean(publicConfig?.nft_inventory_enabled || nft?.list_price_stars);
  const canBuy =
    canPurchase &&
    (inventoryMarketplace || (recipient.valid && !recipient.checking)) &&
    !!nft &&
    hasPrice &&
    !submitting;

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

  const openBuyConfirm = useCallback(() => {
    if (!inventoryMarketplace) {
      setForceError(true);
      recipientRef.current?.validate();
    }
    if (
      (!inventoryMarketplace && !recipient.valid) ||
      !slug ||
      submitting ||
      !hasPrice ||
      !canPurchase
    ) return;
    setBuyConfirmOpen(true);
  }, [canPurchase, hasPrice, inventoryMarketplace, recipient.valid, slug, submitting]);

  const confirmBuy = useCallback(async () => {
    if (!slug || submitting || !hasPrice || !canPurchase) return false;
    setSubmitting(true);
    try {
      const body: Record<string, string> = {
        asset: "NFT",
        fiat_currency: "UZS",
        idempotency_key: newIdempotencyKey(),
        nft_slug: slug,
      };
      if (!inventoryMarketplace) body.recipient = recipient.normalized;
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setBuyConfirmOpen(false);
      if (inventoryMarketplace) {
        notifyInventoryMutation({ slug, action: "buy", refreshRewards: true });
        removeNftFromMarketplaceCaches(slug);
        if (nft) {
          prependOwnedInventoryCaches({
            ...nft,
            is_owner: true,
            status: "owned",
            list_price_stars: undefined,
          });
        }
        publishLocalDomainEvent(REWARD_BALANCE_CHANGED, { reason: "order_nft", slug });
        void refreshMe().catch(() => undefined);
        showToast(t.orderToast_completed, "success", 4000, `nft-buy:${order.id}`, false);
        router.push(`/inventory/${encodeURIComponent(slug)}`);
      } else {
        noteLocalDomainMutation(["orders", "home"]);
        if (!(order.risk_review || order.meta_safe?.risk_review)) {
          showToast(t.orderCreated, "success");
        }
        router.push(`/orders/${order.id}/success`);
      }
      return true;
    } catch (err) {
      showApiErrorToast(err, locale);
      return false;
    } finally {
      setSubmitting(false);
    }
  }, [
    canPurchase,
    hasPrice,
    inventoryMarketplace,
    locale,
    recipient.normalized,
    recipient.valid,
    router,
    slug,
    submitting,
    t.orderCreated,
    t.orderToast_completed,
    nft,
    refreshMe,
  ]);

  const applyInventoryAction = useCallback(
    async (action: "list" | "price" | "unlist" | "withdraw", priceStars?: number) => {
      if (!slug || inventoryAction) return false;
      setInventoryAction(true);
      try {
        const withPrice = action === "list" || action === "price";
        const next = await apiFetch<NftListing>(
          `/inventory/${encodeURIComponent(slug)}/${action === "price" ? "price" : action}`,
          {
            method: action === "price" ? "PATCH" : "POST",
            body: withPrice
              ? JSON.stringify({ price_stars: Number(priceStars) })
              : undefined,
          },
        );
        notifyInventoryMutation({ slug, action });
        setPriceOpen(false);
        setUnlistConfirmOpen(false);
        if (action === "withdraw") {
          router.replace("/inventory/owned");
        } else {
          mutate((prev) => {
            const base = prev && typeof prev === "object" ? prev : ({} as NftListing);
            return { ...base, ...next };
          });
          patchOwnedInventoryCaches(slug, next);
          if (action === "list") {
            upsertNftInMarketplaceCaches(next);
            showToast(t.inventoryListedToast, "success", 3200, `nft-list:${slug}`, false);
          } else if (action === "price") {
            upsertNftInMarketplaceCaches(next);
            showToast(t.inventoryPriceUpdatedToast, "success", 3200, `nft-price:${slug}`, false);
          } else if (action === "unlist") {
            removeNftFromMarketplaceCaches(slug);
            showToast(t.inventoryUnlistToast, "success", 3200, `nft-unlist:${slug}`, false);
          }
        }
        return true;
      } catch (err) {
        showApiErrorToast(err, locale);
        return false;
      } finally {
        setInventoryAction(false);
      }
    },
    [
      inventoryAction,
      locale,
      mutate,
      router,
      slug,
      t.inventoryListedToast,
      t.inventoryPriceUpdatedToast,
      t.inventoryUnlistToast,
    ],
  );

  const openPrice = useCallback(() => {
    setPriceOpen(true);
  }, []);

  const onSellSubmit = useCallback(
    (priceStars: number) => {
      return applyInventoryAction(nft?.status === "listed" ? "price" : "list", priceStars);
    },
    [applyInventoryAction, nft?.status],
  );

  const ownerInventoryCta = isOwner && inventoryDetail && nft?.status !== "listed";
  const ownerListed = isOwner && nft?.status === "listed";

  const onOwnerSellClick = useCallback(() => {
    openPrice();
  }, [openPrice]);

  const onOwnerWithdrawClick = useCallback(() => {
    if (!slug) return;
    router.push(`/inventory/${encodeURIComponent(slug)}/withdraw`);
  }, [router, slug]);

  const openUnlistConfirm = useCallback(() => {
    setUnlistConfirmOpen(true);
  }, []);

  const confirmUnlist = useCallback(() => {
    return applyInventoryAction("unlist");
  }, [applyInventoryAction]);

  useBottomCta(
    ownerListed
      ? {
          enabled: Boolean(nft),
          label: t.inventoryUnlist,
          variant: "secondary" as const,
          disabled: inventoryAction || unlistConfirmOpen,
          loading: inventoryAction,
          onClick: openUnlistConfirm,
        }
      : ownerInventoryCta
        ? {
            enabled: Boolean(nft),
            label: t.inventoryList,
            disabled: inventoryAction,
            loading: inventoryAction,
            onClick: onOwnerSellClick,
            secondary: {
              label: t.inventoryWithdraw,
              ariaLabel: t.inventoryWithdraw,
              disabled: inventoryAction,
              loading: inventoryAction,
              onClick: onOwnerWithdrawClick,
            },
            secondaryFirst: true,
          }
        : {
            enabled: Boolean(nft),
            label: isOwner ? t.inventoryList : t.buyCta,
            disabled: isOwner ? inventoryAction : !canBuy,
            loading: isOwner ? inventoryAction : submitting,
            onClick: isOwner ? onOwnerSellClick : openBuyConfirm,
          },
  );

  if (!nftEnabled) return null;

  if (loading && !nft) {
    return (
      <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
        <div
          className="aspect-square w-full lg:rounded-[16px]"
          style={{ backgroundColor: extractedBg ?? HERO_FALLBACK_BG }}
        />
        <div className="flex flex-col gap-3 px-[var(--space-page-x)] py-[var(--space-page-y)] lg:px-0 lg:py-0">
          <Skeleton className="h-12 w-full rounded-[16px]" />
          <Skeleton className="h-12 w-full rounded-[16px]" />
        </div>
      </PageContainer>
    );
  }

  if (!nft) return null;

  const telegramUrl = (nft.telegram_url || "").trim() || (slug ? `https://t.me/nft/${slug}` : "");

  return (
    <>
    <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
      <div
        ref={heroRef}
        data-onboard="nft-detail-hero"
        className={cn(
          "relative aspect-square w-full overflow-hidden lg:rounded-[16px]",
          !extractedBg && "transition-colors duration-300",
        )}
        style={{ backgroundColor: heroBg }}
      >
        <div
          className={cn(
            "relative flex h-full flex-col items-center justify-center",
            "px-2 pb-16 pt-2 lg:pb-2",
          )}
        >
          <div className="relative">
            {heroColorReady && mediaSize > 0 ? (
              <GiftAnimation
                previewUrl={previewUrl}
                fallbackPreviewUrl={useLargePreview ? proxyThumb : undefined}
                animatedUrl={animatedUrl}
                isAnimated={Boolean(nft.is_animated)}
                size={mediaSize}
                edgeFade={!desktopBrowser}
                variant="nft"
              />
            ) : null}
            {/* Extra soft blend into hero bg (works even if mask is harsh on some WebViews). */}
            <div
              className="pointer-events-none absolute inset-0 lg:hidden"
              style={{
                background: `radial-gradient(ellipse 72% 72% at 50% 46%, transparent 40%, ${heroBg} 100%)`,
              }}
              aria-hidden
            />
          </div>
        </div>

        {/* Long soft dissolve hero → page (avoid a hard green/black cut). */}
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 z-[1] h-[48%] lg:hidden"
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
              <StarsMark className="ml-1 inline-block h-5 w-5 align-[-2px]" />
            </span>
          ) : !nft && loading ? (
            <Skeleton className="h-8 w-28 rounded-full bg-black/45" />
          ) : null}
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

      <div className="flex flex-col gap-3 px-[var(--space-page-x)] pb-[var(--space-page-y)] lg:justify-center lg:px-0 lg:pb-0">
        {!isOwner && !inventoryMarketplace ? (
          <div data-onboard="nft-detail-recipient">
            <RecipientUsernameField
              ref={recipientRef}
              asset="NFT"
              forceError={forceError}
              onStateChange={setRecipient}
            />
          </div>
        ) : null}

        {attrRows.length > 0 ? (
          <div className="overflow-hidden rounded-[16px] bg-surface" data-onboard="nft-detail-attributes">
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

        {isOwner && !inventoryDetail && nft.status !== "listed" ? (
          <div className="grid grid-cols-2 gap-2">
            <Button
              type="button"
              variant="ghost"
              className="col-span-2"
              disabled={inventoryAction}
              onClick={onOwnerWithdrawClick}
            >
              {t.inventoryWithdraw}
            </Button>
          </div>
        ) : !isOwner ? (
          <Button type="button" className="sr-only" disabled={!canBuy} onClick={openBuyConfirm}>
            {t.buyCta}
          </Button>
        ) : null}
        <DesktopInlineCta />
      </div>
    </PageContainer>
    <NftSellSheet
      open={priceOpen}
      onClose={() => setPriceOpen(false)}
      onSubmit={onSellSubmit}
      nft={{ name: nft.name, title: nft.title, previewUrl }}
      initialPriceStars={
        nft.list_price_stars != null ? Number(nft.list_price_stars) || null : null
      }
      submitting={inventoryAction}
    />
    <NftBuyConfirmSheet
      open={buyConfirmOpen}
      onClose={() => setBuyConfirmOpen(false)}
      onConfirm={confirmBuy}
      nft={{ name: nft.name, title: nft.title, previewUrl }}
      priceLabel={price || ""}
      confirming={submitting}
    />
    <NftUnlistConfirmSheet
      open={unlistConfirmOpen}
      onClose={() => {
        if (inventoryAction) return;
        setUnlistConfirmOpen(false);
      }}
      onConfirm={confirmUnlist}
      nft={{ name: nft.name, title: nft.title, previewUrl }}
      priceLabel={price || ""}
      confirming={inventoryAction}
    />
    </>
  );
}

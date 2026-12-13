"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { GiftAnimation } from "@/components/gifts/gift-animation";
import { DesktopInlineCta } from "@/components/layout/desktop-inline-cta";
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
import { type TelegramGift, giftDisplayTitle } from "@/lib/gifts";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useAutoResizeTextarea } from "@/lib/hooks/use-auto-resize-textarea";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { formatDiscountBadge, newIdempotencyKey, type Order } from "@/lib/orders";
import { showToast } from "@/lib/toast-store";
import { warmGiftRecipientValidate } from "@/lib/warm-gift-recipient";
import { warmImageUrl, warmLottieUrl } from "@/lib/warm-media";

const MESSAGE_MAX = 200;

export default function GiftDetailPage() {
  const params = useParams<{ id: string }>();
  const giftId = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, publicConfig, user } = useAuth();
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const messageRef = useRef<HTMLTextAreaElement>(null);
  const heroRef = useRef<HTMLDivElement>(null);
  const mediaLockedRef = useRef(false);
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [anonymous, setAnonymous] = useState(false);
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [forceError, setForceError] = useState(false);
  // 0 until first layout — lock afterward so Telegram keyboard can't shrink media.
  const [mediaSize, setMediaSize] = useState(0);

  useAutoResizeTextarea(messageRef, message, 4);

  const giftFetcher = useCallback(() => {
    if (!giftId) return Promise.reject(new Error("missing gift"));
    return apiFetch<TelegramGift>(
      `/gifts/${encodeURIComponent(giftId)}?locale=${encodeURIComponent(locale)}`,
    );
  }, [giftId, locale]);

  const { data: gift, loading, error } = useCachedQuery<TelegramGift>(
    giftId ? `gifts:detail:${giftId}:${priceUserKey}` : null,
    giftFetcher,
    { staleMs: 60_000 },
  );

  useEffect(() => {
    if (!gift) return;
    warmImageUrl(gift.preview_url || gift.thumb_url);
    if (gift.is_animated) warmLottieUrl(gift.animated_url);
  }, [gift]);

  useEffect(() => {
    if (!user || !giftId) return;
    warmGiftRecipientValidate({
      giftId: gift?.gift_id || giftId,
      giftKind: "unlimited",
    });
  }, [user, giftId, gift?.gift_id]);

  useLayoutEffect(() => {
    mediaLockedRef.current = false;
    setMediaSize(0);
    const el = heroRef.current;
    if (!el) return;
    const apply = (width: number, height: number) => {
      const next = Math.max(220, Math.round(Math.min(width, height) * 0.9));
      setMediaSize((prev) => {
        // Ignore shrink from keyboard / visualViewport — keep first good size.
        if (mediaLockedRef.current && next < prev) return prev;
        if (next > 0) mediaLockedRef.current = true;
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
  }, [Boolean(gift)]);

  useEffect(() => {
    if (!giftId || isNotFoundError(error) || (!loading && !gift && error)) {
      router.replace("/shop");
      return;
    }
    if (!loading && !gift && !error) {
      router.replace("/shop");
    }
  }, [error, gift, giftId, loading, router]);

  const title = giftDisplayTitle(gift, locale);
  usePageHeaderTitle(gift ? title : null, { loading: Boolean(giftId) && !gift && loading });

  usePageOnboardingReady("/gifts/detail", Boolean(gift));

  const price =
    gift?.amount_fiat != null
      ? formatUzsAsDisplay(gift.amount_fiat, currencyId, publicConfig, locale)
      : null;
  const hasPrice = gift?.amount_fiat != null && String(gift.amount_fiat).length > 0;
  const discountBadge = formatDiscountBadge(gift?.subscription_discount_percent);
  const canBuy = recipient.valid && !recipient.checking && !!gift && hasPrice && !submitting;

  const onBuy = useCallback(async () => {
    setForceError(true);
    recipientRef.current?.validate();
    if (!recipient.valid || !giftId || submitting || !hasPrice) return;
    setSubmitting(true);
    try {
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify({
          asset: "GIFTS",
          fiat_currency: "UZS",
          recipient: recipient.normalized,
          idempotency_key: newIdempotencyKey(),
          gift_id: giftId,
          gift_anonymous: anonymous,
          gift_message: message.trim().slice(0, MESSAGE_MAX),
        }),
      });
      noteLocalDomainMutation(["orders", "home"]);
      if (!(order.risk_review || order.meta_safe?.risk_review)) {
        showToast(t.orderCreated, "success");
      }
      router.push(`/orders/${order.id}/success`);
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    anonymous,
    giftId,
    hasPrice,
    locale,
    message,
    recipient.normalized,
    recipient.valid,
    router,
    submitting,
    t.orderCreated,
  ]);

  useBottomCta({
    enabled: !!gift,
    label: t.buyCta,
    disabled: !canBuy,
    loading: submitting,
    onClick: () => void onBuy(),
  });

  if (loading && !gift) {
    return (
      <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
        <Skeleton className="aspect-square w-full rounded-none lg:rounded-[16px]" />
        <div className="flex flex-col gap-4 px-[var(--space-page-x)] py-[var(--space-page-y)] lg:px-0 lg:py-0">
          <Skeleton className="h-12 w-full rounded-full" />
          <Skeleton className="h-12 w-full rounded-full" />
        </div>
      </PageContainer>
    );
  }

  if (!gift) {
    return null;
  }

  return (
    <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
      {/* Width-locked square — no vh so Telegram keyboard can't shrink the hero. */}
      <div
        ref={heroRef}
        data-onboard="gift-detail-hero"
        className={cn(
          "relative aspect-square w-full overflow-hidden bg-surface lg:rounded-[16px]",
          "-mt-[var(--mobile-top-clearance)] lg:mt-0",
        )}
      >
        <div
          className="absolute inset-0 bg-surface lg:hidden"
          style={{
            maskImage:
              "linear-gradient(to bottom, #000 42%, rgba(0,0,0,0.85) 62%, transparent 100%)",
            WebkitMaskImage:
              "linear-gradient(to bottom, #000 42%, rgba(0,0,0,0.85) 62%, transparent 100%)",
          }}
          aria-hidden
        />

        <div
          className={cn(
            "relative flex h-full flex-col items-center justify-center",
            "px-[var(--space-page-x)] pt-[calc(var(--mobile-top-clearance)+0.5rem)] pb-14 lg:p-0",
          )}
        >
          {mediaSize > 0 ? (
            <GiftAnimation
              previewUrl={gift.preview_url || gift.thumb_url}
              animatedUrl={gift.animated_url}
              isAnimated={gift.is_animated}
              size={mediaSize}
              variant="gift"
            />
          ) : null}
        </div>

        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 z-[1] h-[42%] lg:hidden"
          style={{
            background:
              "linear-gradient(to top, var(--background) 0%, color-mix(in srgb, var(--background) 65%, transparent) 32%, color-mix(in srgb, var(--background) 22%, transparent) 62%, transparent 100%)",
          }}
          aria-hidden
        />

        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-[2] flex justify-center px-[var(--space-page-x)] pb-4">
          {price ? (
            <span
              className={cn(
                "rounded-full border border-border-subtle bg-surface/90 px-3.5 py-1.5 text-foreground backdrop-blur-sm",
                "shadow-[var(--float-panel-shadow)]",
                "text-[18px] font-semibold tabular-nums leading-none",
              )}
            >
              {price}
            </span>
          ) : (
            <Skeleton className="h-8 w-28 rounded-full bg-surface-elevated" />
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

      <div className="flex flex-col gap-4 px-[var(--space-page-x)] pb-[var(--space-page-y)] lg:justify-center lg:px-0 lg:pb-0">
        <div data-onboard="gift-detail-recipient">
          <RecipientUsernameField
            ref={recipientRef}
            asset="GIFTS"
            giftId={giftId}
            forceError={forceError}
            onStateChange={setRecipient}
          />
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="gift-message" className="text-[12.5px] font-semibold text-foreground">
              {t.giftMessageOptional}
            </label>
            {message.length > 0 ? (
              <span className="text-[11.5px] font-medium tabular-nums text-muted-foreground">
                {message.length}/{MESSAGE_MAX}
              </span>
            ) : null}
          </div>
          <textarea
            ref={messageRef}
            id="gift-message"
            value={message}
            maxLength={MESSAGE_MAX}
            rows={1}
            onChange={(e) => setMessage(e.target.value.slice(0, MESSAGE_MAX))}
            placeholder={t.giftMessagePlaceholder}
            className={cn(
              "starpay-field min-h-12 w-full resize-none overflow-hidden rounded-full border border-border bg-surface",
              "px-4 py-3 text-[12.5px] font-medium leading-[19px] text-foreground",
              "placeholder:text-muted-foreground/60",
              "outline-none focus:border-primary",
            )}
          />
        </div>

        <label className="flex items-center justify-between gap-3 rounded-[16px] bg-surface px-4 py-3.5">
          <span className="text-[12.5px] font-semibold text-foreground">{t.giftAnonymous}</span>
          <button
            type="button"
            role="switch"
            aria-checked={anonymous}
            onClick={() => setAnonymous((v) => !v)}
            className={cn(
              "relative h-7 w-12 shrink-0 rounded-full transition",
              anonymous ? "bg-primary" : "bg-surface-elevated",
            )}
          >
            <span
              className={cn(
                "absolute top-0.5 h-6 w-6 rounded-full bg-white transition",
                anonymous ? "left-[22px]" : "left-0.5",
              )}
            />
          </button>
        </label>

        <Button type="button" className="sr-only" disabled={!canBuy} onClick={() => void onBuy()}>
          {t.buyCta}
        </Button>
        <DesktopInlineCta />
      </div>
    </PageContainer>
  );
}

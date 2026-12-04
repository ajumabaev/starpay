"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { GiftAnimation } from "@/components/gifts/gift-animation";
import { SpendGiftConfirmSheet } from "@/components/home/spend-gift-confirm-sheet";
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
import { giftDisplayTitle } from "@/lib/gifts";
import { useAutoResizeTextarea } from "@/lib/hooks/use-auto-resize-textarea";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { dictionaries } from "@/lib/i18n";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { invalidateQueryCache } from "@/lib/query-cache";
import type { SpendGiftClaim, SpendGiftTierProgress } from "@/lib/spend-gifts";
import { warmImageUrl, warmLottieUrl } from "@/lib/warm-media";

const MESSAGE_MAX = 200;

export default function SpendGiftDetailPage() {
  const params = useParams<{ tierId: string }>();
  const tierId = params?.tierId ? decodeURIComponent(params.tierId) : "";
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const messageRef = useRef<HTMLTextAreaElement>(null);
  const heroRef = useRef<HTMLDivElement>(null);
  const mediaLockedRef = useRef(false);

  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [anonymous, setAnonymous] = useState(false);
  const [message, setMessage] = useState("");
  const [forceError, setForceError] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  // 0 until first layout — lock afterward so Telegram keyboard can't shrink media.
  const [mediaSize, setMediaSize] = useState(0);

  useAutoResizeTextarea(messageRef, message, 4);

  const fetcher = useCallback(() => {
    if (!tierId) return Promise.reject(new Error("missing tier"));
    return apiFetch<SpendGiftTierProgress>(`/spend-gifts/tiers/${encodeURIComponent(tierId)}`);
  }, [tierId]);

  const { data: tier, loading, error, reload } = useCachedQuery<SpendGiftTierProgress>(
    tierId ? `spend-gifts:tier:${tierId}` : null,
    fetcher,
    { staleMs: 15_000 },
  );

  useEffect(() => {
    if (!tier?.gift) return;
    warmImageUrl(tier.gift.preview_url || tier.gift.thumb_url);
    if (tier.gift.is_animated) warmLottieUrl(tier.gift.animated_url);
  }, [tier]);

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
  }, [Boolean(tier)]);

  useEffect(() => {
    if (!tierId || isNotFoundError(error) || (!loading && !tier && error)) {
      router.replace("/shop");
      return;
    }
    if (!loading && !tier && !error) router.replace("/shop");
  }, [error, loading, router, tier, tierId]);

  const gift = tier?.gift;
  const title = gift ? giftDisplayTitle(gift, locale) : null;
  usePageHeaderTitle(gift ? title : null, {
    loading: Boolean(tierId) && !tier && loading,
  });

  const canOpenConfirm =
    Boolean(tier?.unlocked && !tier?.claimed_today) &&
    recipient.valid &&
    !recipient.checking &&
    !submitting;

  const onGet = useCallback(() => {
    setForceError(true);
    recipientRef.current?.validate();
    if (!canOpenConfirm) return;
    setConfirmOpen(true);
  }, [canOpenConfirm]);

  const onConfirm = useCallback(async () => {
    if (!tierId || submitting) return false;
    setSubmitting(true);
    try {
      const claim = await apiFetch<SpendGiftClaim>("/spend-gifts/claim", {
        method: "POST",
        body: JSON.stringify({
          tier_id: tierId,
          recipient: recipient.normalized,
          anonymous,
          message: message.trim().slice(0, MESSAGE_MAX),
        }),
      });
      invalidateQueryCache("spend-gifts:");
      noteLocalDomainMutation(["home"]);
      setConfirmOpen(false);
      router.push(`/rewards/spend-gifts/claims/${encodeURIComponent(claim.id)}/success`);
      return true;
    } catch (err) {
      showApiErrorToast(err, locale);
      void reload();
      return false;
    } finally {
      setSubmitting(false);
    }
  }, [
    anonymous,
    locale,
    message,
    recipient.normalized,
    reload,
    router,
    submitting,
    tierId,
  ]);

  useBottomCta({
    enabled: !!tier,
    label: t.spendGiftGetCta,
    disabled: !canOpenConfirm,
    loading: submitting,
    onClick: onGet,
  });

  if (loading && !tier) {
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

  if (!tier || !gift) return null;

  return (
    <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
      {/* Width-locked square — no vh so Telegram keyboard can't shrink the hero. */}
      <div
        ref={heroRef}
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
      </div>

      <div className="flex flex-col gap-4 px-[var(--space-page-x)] pb-[var(--space-page-y)] lg:justify-center lg:px-0 lg:pb-0">
        <RecipientUsernameField
          ref={recipientRef}
          asset="GIFTS"
          giftId={gift.gift_id}
          forceError={forceError}
          onStateChange={setRecipient}
        />

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="spend-gift-message"
              className="text-[12.5px] font-semibold text-foreground"
            >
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
            id="spend-gift-message"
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

        <Button type="button" className="sr-only" disabled={!canOpenConfirm} onClick={onGet}>
          {t.spendGiftGetCta}
        </Button>
        <DesktopInlineCta />
      </div>

      <SpendGiftConfirmSheet
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        onConfirm={onConfirm}
        gift={gift}
        recipient={recipient.normalized}
        message={message}
        anonymous={anonymous}
        confirming={submitting}
      />
    </PageContainer>
  );
}

"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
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
import { INVENTORY_DOMAIN_EVENTS, noteLocalDomainMutation } from "@/lib/domain-sync";
import { giftDisplayTitle, type TelegramGift } from "@/lib/gifts";
import { useAutoResizeTextarea } from "@/lib/hooks/use-auto-resize-textarea";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { dictionaries } from "@/lib/i18n";
import type { InventoryGiftItem } from "@/lib/inventory-gifts";
import {
  markQueryCacheStale,
  removePagedQueryItem,
  writeQueryCache,
} from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import { warmGiftRecipientValidate } from "@/lib/warm-gift-recipient";
import { warmImageUrl, warmLottieUrl } from "@/lib/warm-media";

const MESSAGE_MAX = 200;

function asTelegramGift(row: InventoryGiftItem): TelegramGift | null {
  if (row.gift?.gift_id) return row.gift;
  if (!row.gift_id) return null;
  return {
    id: row.gift_id,
    gift_id: row.gift_id,
    star_count: row.star_count,
    is_animated: Boolean(row.is_animated),
    title: row.title,
    preview_url: row.preview_url || undefined,
    thumb_url: row.thumb_url || undefined,
    animated_url: row.animated_url || undefined,
  };
}

export default function InventoryGiftWithdrawPage() {
  const params = useParams<{ id: string }>();
  const giftId = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, user } = useAuth();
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
  const [mediaSize, setMediaSize] = useState(0);

  useAutoResizeTextarea(messageRef, message, 4);

  const fetcher = useCallback(() => {
    if (!giftId) return Promise.reject(new Error("missing gift"));
    return apiFetch<InventoryGiftItem>(`/inventory/gifts/${encodeURIComponent(giftId)}`);
  }, [giftId]);

  const { data: row, loading, error, reload } = useCachedQuery<InventoryGiftItem>(
    giftId ? `inventory:gift:${giftId}` : null,
    fetcher,
    { staleMs: 15_000 },
  );

  useDomainEventReload(INVENTORY_DOMAIN_EVENTS, reload, {
    scope: "inventory",
    debounceMs: 180,
    invalidatePrefix: "inventory:gift",
  });

  const gift = useMemo(() => (row ? asTelegramGift(row) : null), [row]);

  useEffect(() => {
    if (!gift) return;
    warmImageUrl(gift.preview_url || gift.thumb_url);
    if (gift.is_animated) warmLottieUrl(gift.animated_url);
  }, [gift]);

  useEffect(() => {
    if (!user || !gift?.gift_id) return;
    warmGiftRecipientValidate({ giftId: gift.gift_id, giftKind: "unlimited" });
  }, [user, gift?.gift_id]);

  useLayoutEffect(() => {
    mediaLockedRef.current = false;
    setMediaSize(0);
    const el = heroRef.current;
    if (!el) return;
    const apply = (width: number, height: number) => {
      const next = Math.max(220, Math.round(Math.min(width, height) * 0.9));
      setMediaSize((prev) => {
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
  }, [Boolean(row)]);

  useEffect(() => {
    if (!giftId || isNotFoundError(error) || (!loading && !row && error)) {
      router.replace("/inventory/gifts");
      return;
    }
    if (!loading && !row && !error) router.replace("/inventory/gifts");
  }, [error, giftId, loading, router, row]);

  useEffect(() => {
    if (!row) return;
    if (row.status === "withdrawn" || row.status === "withdrawing") {
      router.replace("/inventory/gifts");
    }
  }, [row, router]);

  const title = gift ? giftDisplayTitle(gift, locale) : null;
  usePageHeaderTitle(gift ? title : null, {
    loading: Boolean(giftId) && !row && loading,
  });

  const available = row?.status === "in_inventory";
  const canOpenConfirm =
    available && recipient.valid && !recipient.checking && !submitting;

  const onGet = useCallback(() => {
    setForceError(true);
    recipientRef.current?.validate();
    if (!canOpenConfirm) return;
    setConfirmOpen(true);
  }, [canOpenConfirm]);

  const onConfirm = useCallback(async () => {
    if (!giftId || submitting) return false;
    setSubmitting(true);
    try {
      const updated = await apiFetch<InventoryGiftItem>(
        `/inventory/gifts/${encodeURIComponent(giftId)}/withdraw`,
        {
          method: "POST",
          body: JSON.stringify({
            recipient: recipient.normalized,
            anonymous,
            message: message.trim().slice(0, MESSAGE_MAX),
          }),
        },
      );
      writeQueryCache(`inventory:gift:${giftId}`, updated);
      removePagedQueryItem<InventoryGiftItem>("inventory:gifts", (row) => row.id === updated.id);
      markQueryCacheStale("inventory:gifts");
      markQueryCacheStale("inventory:history");
      noteLocalDomainMutation(["inventory"]);
      showToast(
        t.withdrawToast_submitted,
        "success",
        3200,
        `gift-withdraw-submitted:${updated.id}`,
        false,
      );
      setConfirmOpen(false);
      router.replace("/inventory/gifts");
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
    giftId,
    locale,
    message,
    recipient.normalized,
    reload,
    router,
    submitting,
    t.withdrawToast_submitted,
  ]);

  useBottomCta({
    enabled: !!row && available,
    label: t.inventoryWithdraw,
    disabled: !canOpenConfirm,
    loading: submitting,
    onClick: onGet,
  });

  if (loading && !row) {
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

  if (!row || !gift) return null;

  return (
    <PageContainer className="flex flex-col gap-4 !px-0 !py-0 lg:grid lg:grid-cols-2 lg:items-center lg:gap-6 lg:!px-[var(--space-page-x)] lg:!py-[var(--space-page-y)]">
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
              htmlFor="inventory-gift-message"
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
            id="inventory-gift-message"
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
          {t.inventoryWithdraw}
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

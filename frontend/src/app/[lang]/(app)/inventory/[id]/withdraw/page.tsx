"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { NotFoundView } from "@/components/not-found-view";
import { GiftAnimation } from "@/components/gifts/gift-animation";
import { PageContainer } from "@/components/layout/page-section";
import { NftWithdrawConfirmSheet } from "@/components/nfts/nft-withdraw-confirm-sheet";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { INVENTORY_DOMAIN_EVENTS, REWARD_BALANCE_CHANGED } from "@/lib/domain-sync";
import { publishLocalDomainEvent } from "@/lib/domain-events";
import {
  notifyInventoryMutation,
  removeNftFromMarketplaceCaches,
  removeNftFromOwnedInventoryCaches,
} from "@/lib/inventory-sync";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { dictionaries } from "@/lib/i18n";
import {
  type NftListing,
  nftLottieProxyUrl,
  nftPreviewProxyUrl,
} from "@/lib/nfts";
import { invalidateQueryCache, markQueryCacheStale } from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import { warmImageUrl, warmLottieUrl } from "@/lib/warm-media";

const PREVIEW_SIZE = 180;

export default function InventoryNftWithdrawPage() {
  const params = useParams<{ id: string }>();
  const slug = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, user, publicConfig, refreshMe } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [continueAttempted, setContinueAttempted] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const fetcher = useCallback(() => {
    if (!slug) return Promise.reject(new Error("missing nft"));
    return apiFetch<NftListing>(`/inventory/${encodeURIComponent(slug)}`);
  }, [slug]);

  const { data: nft, loading, error, reload } = useCachedQuery<NftListing>(
    slug ? `inventory:detail:${slug}:${priceUserKey}` : null,
    fetcher,
    { staleMs: 90_000 },
  );

  useDomainEventReload(INVENTORY_DOMAIN_EVENTS, reload, {
    scope: "inventory",
    debounceMs: 180,
    invalidatePrefix: "inventory:",
  });

  useEffect(() => {
    if (!slug || !(isNotFoundError(error) || (!loading && !nft && error))) return;
    invalidateQueryCache("inventory:");
  }, [slug, error, loading, nft]);

  useEffect(() => {
    if (!slug) return;
    warmImageUrl(nftPreviewProxyUrl(slug));
    warmImageUrl(nftPreviewProxyUrl(slug, { size: "large" }));
    warmLottieUrl(nftLottieProxyUrl(slug));
  }, [slug]);

  usePageHeaderTitle(nft?.name ?? null, {
    loading: Boolean(slug) && !nft && loading,
  });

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

  const canContinue =
    Boolean(nft) && recipient.valid && !recipient.checking && !submitting;

  const onContinue = useCallback(() => {
    setContinueAttempted(true);
    if (!recipient.valid) {
      recipientRef.current?.validate();
      return;
    }
    if (!canContinue) return;
    setConfirmOpen(true);
  }, [canContinue, recipient.valid]);

  const withdrawFeeStars = publicConfig?.nft_withdraw_fee_stars ?? 25;

  const onConfirmWithdraw = useCallback(async () => {
    if (!slug || submitting || !recipient.valid) return false;
    setSubmitting(true);
    try {
      await apiFetch(`/inventory/${encodeURIComponent(slug)}/withdraw`, {
        method: "POST",
        body: JSON.stringify({ recipient: recipient.normalized }),
      });
      notifyInventoryMutation({ slug, action: "withdraw", refreshRewards: true });
      removeNftFromOwnedInventoryCaches(slug);
      removeNftFromMarketplaceCaches(slug);
      markQueryCacheStale("inventory:");
      markQueryCacheStale("rewards:");
      publishLocalDomainEvent(REWARD_BALANCE_CHANGED, { reason: "nft_withdraw_fee", slug });
      void refreshMe().catch(() => undefined);
      showToast(t.inventoryWithdrawToast, "success", 3200, `nft-withdraw:${slug}`, false);
      setConfirmOpen(false);
      router.replace("/inventory/owned");
      return true;
    } catch (err) {
      showApiErrorToast(err, locale);
      return false;
    } finally {
      setSubmitting(false);
    }
  }, [
    locale,
    recipient.normalized,
    recipient.valid,
    refreshMe,
    router,
    slug,
    submitting,
    t.inventoryWithdrawToast,
  ]);

  useBottomCta({
    enabled: Boolean(nft),
    label: t.withdrawContinue,
    disabled: !canContinue || confirmOpen,
    onClick: onContinue,
  });

  if (loading && !nft) {
    return (
      <PageContainer className="flex flex-col gap-4">
        <div className="flex justify-center pt-2">
          <Skeleton className="h-[180px] w-[180px] rounded-[16px]" />
        </div>
        <Skeleton className="h-12 w-full rounded-full" />
        <Skeleton className="h-28 w-full rounded-[16px]" />
      </PageContainer>
    );
  }

  if (!nft) return <NotFoundView />;

  const previewUrl = nftPreviewProxyUrl(slug, { size: "large" }) || nft.preview_url || "";
  const animatedUrl = nftLottieProxyUrl(slug) || nft.animated_url || "";

  return (
    <>
      <PageContainer className="flex flex-col gap-6">
        <div className="flex justify-center pt-1">
          <div className="overflow-hidden rounded-[16px] bg-surface">
            <GiftAnimation
              previewUrl={previewUrl}
              animatedUrl={animatedUrl}
              isAnimated={Boolean(nft.is_animated)}
              size={PREVIEW_SIZE}
              variant="nft"
              className="rounded-[16px]"
            />
          </div>
        </div>

        <RecipientUsernameField
          ref={recipientRef}
          asset="NFT"
          inputId="starpay-nft-withdraw-username"
          forceError={continueAttempted}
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
      </PageContainer>

      <NftWithdrawConfirmSheet
        open={confirmOpen}
        onClose={() => {
          if (submitting) return;
          setConfirmOpen(false);
        }}
        onConfirm={onConfirmWithdraw}
        nft={{ name: nft.name, title: nft.title, previewUrl }}
        recipient={recipient.normalized}
        feeStars={withdrawFeeStars}
        confirming={submitting}
      />
    </>
  );
}

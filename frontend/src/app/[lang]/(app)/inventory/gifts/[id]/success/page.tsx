"use client";

import { Gift } from "@phosphor-icons/react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { SpendGiftBoolIcon } from "@/components/home/spend-gift-bool-icon";
import { PageContainer } from "@/components/layout/page-section";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { SuccessPageSkeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { copyWithFeedback } from "@/lib/copy";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { shortUsername } from "@/lib/format";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageHeaderTitle } from "@/lib/hooks/use-page-header-title";
import { dictionaries } from "@/lib/i18n";
import type { InventoryGiftItem } from "@/lib/inventory-gifts";

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-4">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="min-w-0 break-all text-right text-xs font-semibold text-foreground">
        {value}
      </span>
    </div>
  );
}

export default function InventoryGiftWithdrawSuccessPage() {
  const params = useParams<{ id: string }>();
  const giftId = params?.id ? decodeURIComponent(params.id) : "";
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();

  const fetcher = useCallback(() => {
    if (!giftId) return Promise.reject(new Error("missing id"));
    return apiFetch<InventoryGiftItem>(`/inventory/gifts/${encodeURIComponent(giftId)}`);
  }, [giftId]);

  const { data: row, loading, error } = useCachedQuery<InventoryGiftItem>(
    giftId ? `inventory:gift:${giftId}` : null,
    fetcher,
    { staleMs: 60_000 },
  );

  usePageHeaderTitle(t.spendGiftSuccessHeader, {
    loading: Boolean(giftId) && !row && loading,
  });

  useEffect(() => {
    if (!giftId || isNotFoundError(error)) {
      router.replace("/inventory/gifts");
      return;
    }
    if (error && !row) showApiErrorToast(error, locale);
  }, [error, giftId, locale, router, row]);

  const copy = (value: string) => {
    copyWithFeedback(value, t.copied, t.actionFailed);
  };

  const recipient = (row?.recipient || "").replace(/^@/, "");
  const sentAt = row?.completed_at || row?.created_at || null;
  const thumb = row?.gift?.thumb_url || row?.gift?.preview_url || row?.thumb_url || row?.preview_url || "";

  return (
    <PageContainer className="flex-1 flex justify-center flex-col gap-[var(--space-section)]">
      {loading && !row ? (
        <SuccessPageSkeleton />
      ) : !row ? null : (
        <div className="flex flex-col gap-6 pb-4">
          <div className="flex flex-col items-center gap-3">
            <span
              className="relative inline-flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-full"
              style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
              aria-hidden
            >
              {thumb.trim() ? (
                <CatalogMediaImage
                  src={thumb}
                  variant="gift"
                  fit="contain"
                  className="h-full w-full"
                  imgClassName="p-2"
                  loading="lazy"
                  surface={false}
                  fallback={
                    <Gift size={34} weight="fill" className="text-primary" aria-hidden />
                  }
                />
              ) : (
                <Gift size={34} weight="fill" className="text-primary" aria-hidden />
              )}
            </span>
            <h1 className="text-xl font-bold tracking-tight text-foreground">
              {t.spendGiftSuccessTitle}
            </h1>
            <p className="max-w-sm text-center text-sm text-muted-foreground">
              {t.spendGiftSuccessHint}
            </p>
          </div>

          <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
            <DetailRow
              label={t.spendGiftSentAt}
              value={sentAt ? formatDateTimeNoSeconds(sentAt, locale, user?.timezone) : "—"}
            />
            <DetailRow
              label={t.recipient}
              value={
                recipient ? (
                  <button
                    type="button"
                    className="text-right text-xs text-primary hover:underline"
                    onClick={() => copy(recipient)}
                    aria-label={t.recipient}
                    title={recipient}
                  >
                    {shortUsername(recipient)}
                  </button>
                ) : (
                  "—"
                )
              }
            />
            {(row.message || "").trim() ? (
              <DetailRow label={t.spendGiftConfirmComment} value={(row.message || "").trim()} />
            ) : null}
            <DetailRow
              label={t.spendGiftConfirmAnonymous}
              value={
                <span className="inline-flex justify-end">
                  <SpendGiftBoolIcon
                    on={Boolean(row.anonymous)}
                    label={row.anonymous ? t.spendGiftConfirmYes : t.spendGiftConfirmNo}
                  />
                </span>
              }
            />
          </div>
        </div>
      )}
    </PageContainer>
  );
}

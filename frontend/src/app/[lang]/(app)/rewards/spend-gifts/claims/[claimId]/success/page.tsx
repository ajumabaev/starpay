"use client";

import { Gift } from "@phosphor-icons/react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { NotFoundView } from "@/components/not-found-view";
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
import type { SpendGiftClaim } from "@/lib/spend-gifts";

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

export default function SpendGiftClaimSuccessPage() {
  const params = useParams<{ claimId: string }>();
  const claimId = params?.claimId ? decodeURIComponent(params.claimId) : "";
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();

  const fetcher = useCallback(() => {
    if (!claimId) return Promise.reject(new Error("missing id"));
    return apiFetch<SpendGiftClaim>(`/spend-gifts/claims/${encodeURIComponent(claimId)}`);
  }, [claimId]);

  const { data: claim, loading, error } = useCachedQuery<SpendGiftClaim>(
    claimId ? `spend-gifts:claim:${claimId}` : null,
    fetcher,
    { staleMs: 60_000 },
  );

  usePageHeaderTitle(t.spendGiftSuccessHeader, {
    loading: Boolean(claimId) && !claim && loading,
  });

  useEffect(() => {
    if (!claimId || isNotFoundError(error)) return;
    if (error && !claim) showApiErrorToast(error, locale);
  }, [claim, claimId, error, locale, router]);

  const copy = (value: string) => {
    copyWithFeedback(value, t.copied, t.actionFailed);
  };

  const sentAt = claim?.completed_at || claim?.created_at || null;

  if (!claimId || isNotFoundError(error)) return <NotFoundView />;

  return (
    <PageContainer className="flex-1 flex justify-center flex-col gap-[var(--space-section)]">
      {loading && !claim ? (
        <SuccessPageSkeleton />
      ) : !claim ? null : (
        <div className="flex flex-col gap-6 pb-4">
          <div className="flex flex-col items-center gap-3">
            <span
              className="relative inline-flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-full"
              style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
              aria-hidden
            >
              {(claim.gift?.thumb_url || claim.gift?.preview_url || "").trim() ? (
                <CatalogMediaImage
                  src={claim.gift.thumb_url || claim.gift.preview_url}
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
          </div>

          <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
            <DetailRow
              label={t.balanceOpOperationId}
              value={
                <button
                  type="button"
                  className="text-right font-mono text-xs text-primary hover:underline"
                  onClick={() => copy(String(claim.number))}
                  aria-label={t.balanceOpOperationId}
                >
                  {claim.number}
                </button>
              }
            />
            <DetailRow
              label={t.spendGiftSentAt}
              value={
                sentAt ? formatDateTimeNoSeconds(sentAt, locale, user?.timezone) : "-"
              }
            />
            <DetailRow
              label={t.recipient}
              value={
                <button
                  type="button"
                  className="text-right text-xs text-primary hover:underline"
                  onClick={() => copy(claim.recipient.replace(/^@/, ""))}
                  aria-label={t.recipient}
                  title={claim.recipient.replace(/^@/, "")}
                >
                  {shortUsername(claim.recipient.replace(/^@/, ""))}
                </button>
              }
            />
            {claim.message.trim() ? (
              <DetailRow label={t.spendGiftConfirmComment} value={claim.message.trim()} />
            ) : null}
            <DetailRow
              label={t.spendGiftConfirmAnonymous}
              value={
                <span className="inline-flex justify-end">
                  <SpendGiftBoolIcon
                    on={claim.anonymous}
                    label={claim.anonymous ? t.spendGiftConfirmYes : t.spendGiftConfirmNo}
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

"use client";

import { Check, Gift, TelegramLogo } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import { ActionSheet } from "@/components/ui/action-sheet";
import { HorizontalScrollFade } from "@/components/ui/horizontal-scroll-fade";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";
import { normalizeDepositGiftGuideImages } from "@/lib/inventory-deposit";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { openTelegramContactLink } from "@/lib/telegram-channel";

type Dict = (typeof dictionaries)["en"];

function DepositStepCard({
  icon,
  title,
  children,
  footer,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="rounded-[14px] bg-surface-elevated p-3">
      <div className="flex gap-3">
        <span
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface text-primary"
          aria-hidden
        >
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold leading-snug text-foreground">{title}</p>
          <div className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">{children}</div>
        </div>
      </div>
      {footer ? <div className="mt-3">{footer}</div> : null}
    </div>
  );
}

function isDefaultDepositGuideImage(src: string): boolean {
  return src.startsWith("/inventory/deposit-guide/");
}

function GiftGuideImages({
  images,
  loading,
  captions,
}: {
  images: string[];
  loading?: boolean;
  captions: string[];
}) {
  const frames = normalizeDepositGiftGuideImages(images);
  if (loading && frames.length === 0) {
    return (
      <div className="flex gap-2.5 overflow-x-hidden pb-0.5">
        {Array.from({ length: 3 }).map((_, index) => (
          <Skeleton key={index} className="aspect-square h-40 w-40 shrink-0 rounded-[12px]" />
        ))}
      </div>
    );
  }
  return (
    <HorizontalScrollFade className="gap-2.5 pb-0.5" fadePx={28}>
      {frames.map((src, index) => {
        const caption = isDefaultDepositGuideImage(src) ? captions[index] || "" : "";
        return (
          <div
            key={`${src}-${index}`}
            className="relative aspect-square h-40 w-40 shrink-0 overflow-hidden rounded-[12px] bg-surface"
          >
            <img src={src} alt="" className="block h-full w-full object-cover" loading="lazy" />
            {caption ? (
              <span className="pointer-events-none absolute inset-x-0 bottom-3 px-2 text-center text-[13px] font-semibold leading-tight text-muted-foreground">
                {caption}
              </span>
            ) : null}
          </div>
        );
      })}
    </HorizontalScrollFade>
  );
}

function DepositStepSkeleton({ withGallery = false }: { withGallery?: boolean }) {
  return (
    <div className="rounded-[14px] bg-surface-elevated p-3">
      <div className="flex gap-3">
        <Skeleton className="h-11 w-11 shrink-0 rounded-full" />
        <div className="min-w-0 flex-1 space-y-2 py-0.5">
          <Skeleton className="h-4 w-3/4 rounded-full" />
          <Skeleton className="h-3 w-full rounded-full" />
        </div>
      </div>
      {withGallery ? (
        <div className="mt-3 flex gap-2.5 overflow-x-hidden">
          {Array.from({ length: 3 }).map((_, index) => (
            <Skeleton key={index} className="aspect-square h-40 w-40 shrink-0 rounded-[12px]" />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function telegramAccountUrl(username: string): string {
  const handle = username.replace(/^@/, "").trim();
  return handle ? `https://t.me/${encodeURIComponent(handle)}` : "";
}

type Props = {
  open: boolean;
  onClose: () => void;
  locale: Locale;
  username?: string | null;
  giftGuideImages?: string[] | null;
  loading?: boolean;
  onboardingReady?: boolean;
};

export function InventoryDepositSheet({
  open,
  onClose,
  locale,
  username,
  giftGuideImages,
  loading,
  onboardingReady = true,
}: Props) {
  const t = dictionaries[locale] as Dict;
  const handle = (username || "").trim().replace(/^@/, "");
  const displayHandle = handle ? `@${handle}` : "";
  const guideImages = normalizeDepositGiftGuideImages(giftGuideImages);
  const guideCaptions = [
    t.inventoryDepositGuideCaption1,
    t.inventoryDepositGuideCaption2,
    t.inventoryDepositGuideCaption3,
    t.inventoryDepositGuideCaption4,
  ];
  const contentReady = onboardingReady && !loading && Boolean(handle);

  useSheetOnboarding("inventory-deposit", open, contentReady);

  return (
    <ActionSheet open={open} onClose={onClose} title={t.inventoryDepositTitle} titleAlign="left">
      <div className="flex flex-col gap-2.5 px-1 pb-2" data-onboard="inventory-deposit-guide">
        {loading || !handle ? (
          <>
            <DepositStepSkeleton />
            <DepositStepSkeleton withGallery />
            <DepositStepSkeleton />
          </>
        ) : (
          <>
            <DepositStepCard
              icon={<TelegramLogo className="h-[22px] w-[22px]" weight="fill" />}
              title={t.inventoryDepositStep1Title}
            >
              <span>
                {t.inventoryDepositStep1Help}{" "}
                <button
                  type="button"
                  onClick={() => openTelegramContactLink(telegramAccountUrl(handle))}
                  className={cn(
                    "font-semibold text-primary",
                    "transition hover:text-primary-hover",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  )}
                >
                  {displayHandle}
                </button>
              </span>
            </DepositStepCard>
            <DepositStepCard
              icon={<Gift className="h-[22px] w-[22px]" weight="duotone" />}
              title={t.inventoryDepositStep2Title}
              footer={
                <GiftGuideImages images={guideImages} loading={loading} captions={guideCaptions} />
              }
            >
              {t.inventoryDepositStep2Help}
            </DepositStepCard>
            <DepositStepCard
              icon={<Check className="h-[22px] w-[22px]" weight="bold" />}
              title={t.inventoryDepositStep3Title}
            >
              {t.inventoryDepositStep3Help}
            </DepositStepCard>
          </>
        )}
      </div>
    </ActionSheet>
  );
}

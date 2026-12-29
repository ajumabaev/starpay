"use client";

import { Gift } from "@phosphor-icons/react";

import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { cn } from "@/lib/cn";
import type { GiveawayPrizePreview } from "@/lib/giveaways";

export function GiveawayPrizeTile({
  prize,
  /** List card uses `bg-surface-elevated`; prize box needs `bg-surface` for contrast (detail page does not). */
  onElevatedSurface = false,
  listThumbOnly = false,
}: {
  prize: GiveawayPrizePreview;
  onElevatedSurface?: boolean;
  /** Giveaway list cards load thumb only; detail can keep preview. */
  listThumbOnly?: boolean;
}) {
  const preview = listThumbOnly
    ? prize.thumb_url || ""
    : prize.preview_url || prize.thumb_url;
  const thumb =
    !listThumbOnly && prize.thumb_url && prize.thumb_url !== preview ? prize.thumb_url : undefined;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div
        className={cn(
          "relative aspect-square w-full overflow-hidden rounded-[12px]",
          onElevatedSurface ? "border border-border/55 bg-surface" : "border border-border/55 bg-surface-elevated",
        )}
      >
        {preview ? (
          <CatalogMediaImage
            src={preview}
            fallbackSrc={thumb}
            alt=""
            variant="gift"
            fit="contain"
            className="absolute inset-0 h-full w-full p-2"
            imgClassName="h-full w-full object-contain"
            sizes="(min-width: 1024px) 96px, 28vw"
            loading="lazy"
            reveal={false}
            surface={false}
            fallback={<Gift size={28} weight="fill" className="text-muted-foreground" aria-hidden />}
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center p-2">
            <Gift size={28} weight="fill" className="text-muted-foreground" aria-hidden />
          </div>
        )}
      </div>
      <p className="truncate text-center text-[11px] font-semibold text-foreground">{prize.title}</p>
    </div>
  );
}
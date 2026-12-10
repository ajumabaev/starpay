"use client";

import { Gift } from "@phosphor-icons/react";

import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import type { GiveawayPrizePreview } from "@/lib/giveaways";

export function GiveawayPrizeTile({ prize }: { prize: GiveawayPrizePreview }) {
  const tint = prize.pattern_color || "color-mix(in srgb, var(--primary) 22%, var(--surface-elevated))";
  const preview = prize.preview_url || prize.thumb_url;
  const thumb = prize.thumb_url && prize.thumb_url !== preview ? prize.thumb_url : undefined;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div
        className="relative aspect-square w-full overflow-hidden rounded-[12px]"
        style={{
          backgroundColor: tint,
          backgroundImage:
            "radial-gradient(circle at 20% 20%, color-mix(in srgb, white 12%, transparent) 0%, transparent 45%), radial-gradient(circle at 80% 80%, color-mix(in srgb, black 8%, transparent) 0%, transparent 40%)",
        }}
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
        ) : null}
      </div>
      <p className="truncate text-center text-[11px] font-semibold text-foreground">{prize.title}</p>
    </div>
  );
}
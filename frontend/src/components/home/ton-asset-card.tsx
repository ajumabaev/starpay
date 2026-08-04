"use client";

import type { Asset } from "@/lib/orders";
import { cn } from "@/lib/cn";

export function TonAssetCard({
  asset,
  label,
  className,
}: {
  asset?: Asset | null;
  label: string;
  className?: string;
}) {
  const name = asset?.name || "Gram";
  const symbol = asset?.symbol || "GRAM";

  return (
    <div
      className={cn(
        "flex items-center gap-3 rounded-[10px] bg-surface px-3 py-3",
        "starpay-card-outline",
        className,
      )}
    >
      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-primary text-base font-bold text-primary-foreground">
        {asset?.icon_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={asset.icon_url} alt="" className="h-7 w-7 object-contain" draggable={false} />
        ) : (
          "◈"
        )}
      </div>
      <div className="min-w-0">
        <p className="text-[0.6875rem] font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
        <p className="truncate text-base font-semibold text-foreground">
          {name} <span className="text-muted-foreground">({symbol})</span>
        </p>
      </div>
    </div>
  );
}

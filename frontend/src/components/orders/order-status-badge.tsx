"use client";

import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";
import { orderStatusLabelKey } from "@/lib/orders";

/** Distinct colors so status is readable at a glance. */
const TONE: Record<string, string> = {
  pending_payment: "bg-ping-warn/20 text-ping-warn",
  paid: "bg-primary/20 text-primary",
  fulfilling: "bg-price/20 text-price",
  swapping: "bg-price/20 text-price",
  sending: "bg-price/20 text-price",
  frozen: "bg-price/20 text-price",
  completed: "bg-ping-good/20 text-ping-good",
  failed: "bg-destructive/20 text-destructive",
  cancelled: "bg-destructive/20 text-destructive",
  expired: "bg-muted/25 text-muted-foreground",
  quote: "bg-muted/25 text-muted-foreground",
};

export function OrderStatusBadge({
  status,
  locale,
  className,
}: {
  status: string;
  locale: Locale;
  className?: string;
}) {
  const t = dictionaries[locale];
  const label = t[orderStatusLabelKey(status)] || status;

  return (
    <span
      className={cn(
        "inline-flex items-center justify-center rounded-[6px] px-2 py-0.5 text-[0.6875rem] font-semibold",
        TONE[status] || "bg-muted/20 text-muted-foreground",
        className,
      )}
    >
      {label}
    </span>
  );
}

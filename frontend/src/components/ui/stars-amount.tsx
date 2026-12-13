import { StarsMark } from "@/components/icons/stars-mark";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { formatInteger } from "@/lib/numbers";

export type StarsAmountPrefix = "" | "+" | "−";

type StarsAmountProps = {
  amount: number;
  iconClassName?: string;
  className?: string;
};

/** Formatted Stars amount (crypto-style grouping) with icon on the right. */
export function StarsCryptoAmount({
  amount,
  prefix = "",
  iconClassName = "h-4 w-4",
  className,
}: {
  amount: string | number;
  prefix?: StarsAmountPrefix;
  iconClassName?: string;
  className?: string;
}) {
  const value = typeof amount === "number" ? formatCrypto(String(amount)) : amount;
  const signed = prefix ? `${prefix}${value}` : value;
  return (
    <span className={cn("inline-flex items-center gap-1 tabular-nums", className)}>
      <span>{signed}</span>
      <StarsMark className={cn("shrink-0", iconClassName)} aria-hidden />
    </span>
  );
}

/** Formatted Stars integer with icon on the right (detail rows). */
export function StarsAmount({
  amount,
  iconClassName = "h-4 w-4",
  className,
}: StarsAmountProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center justify-end gap-1 tabular-nums text-xs font-medium text-foreground",
        className,
      )}
    >
      {formatInteger(amount)}
      <StarsMark className={cn("shrink-0", iconClassName)} aria-hidden />
    </span>
  );
}

type NftSaleFeeLabelProps = {
  beforeMinTemplate: string;
  afterMin: string;
  percent: number;
  minStars: number;
  iconClassName?: string;
};

/** Fee row label, e.g. "Fee (1%, min 1★)". */
export function NftSaleFeeLabel({
  beforeMinTemplate,
  afterMin,
  percent,
  minStars,
  iconClassName = "h-3 w-3",
}: NftSaleFeeLabelProps) {
  const pctText = Number.isInteger(percent) ? String(percent) : String(percent);
  const before = beforeMinTemplate.replace("{percent}", pctText);
  return (
    <span className="inline-flex flex-wrap items-center gap-0.5">
      {before}
      <span className="inline-flex items-center gap-0.5 tabular-nums">
        {formatInteger(minStars)}
        <StarsMark className={cn("shrink-0", iconClassName)} aria-hidden />
      </span>
      {afterMin}
    </span>
  );
}

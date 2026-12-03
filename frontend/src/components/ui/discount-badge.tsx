import { cn } from "@/lib/cn";

/** Volume / promo badge — same chrome as Stars package rows in the mini app. */
export function DiscountBadge({
  label,
  className,
}: {
  label: string;
  className?: string;
}) {
  if (!label) return null;
  return (
    <span
      className={cn(
        "shrink-0 rounded-full bg-red-600 px-2 py-0.5",
        "text-[11px] font-semibold tabular-nums leading-none text-white",
        className,
      )}
    >
      {label}
    </span>
  );
}
import { cn } from "@/lib/cn";

/** Volume / promo badge — same chrome as Stars package rows in the mini app. */
export function DiscountBadge({
  label,
  size = "sm",
  className,
}: {
  label: string;
  size?: "sm" | "md";
  className?: string;
}) {
  if (!label) return null;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full bg-red-600 font-semibold tabular-nums leading-none text-white",
        size === "md" ? "px-2 py-1 text-[12px]" : "px-2 py-0.5 text-[11px]",
        className,
      )}
    >
      {label}
    </span>
  );
}
import { StarIcon } from "@/components/icons/star-icon";
import { cn } from "@/lib/cn";

/** Telegram Stars glyph for balances / rewards / quantity inputs — not the brand logo. */
export function StarsMark({ className }: { className?: string }) {
  return <StarIcon className={cn("block shrink-0", className)} color="#F9A42F" />;
}

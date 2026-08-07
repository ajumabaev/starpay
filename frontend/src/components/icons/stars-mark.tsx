import { StarPayLogo } from "@/components/icons/starpay-logo";
import { cn } from "@/lib/cn";

/** Reward / balance Stars glyph (same mark as brand logo). */
export function StarsMark({ className }: { className?: string }) {
  return <StarPayLogo className={cn("block shrink-0", className)} />;
}

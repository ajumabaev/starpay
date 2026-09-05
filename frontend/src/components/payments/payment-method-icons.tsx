import type { PaymentMethodId } from "@/lib/payment-methods";
import { cn } from "@/lib/cn";

/** Circular Uzbekistan flag (HatScripts circle-flags) — designed for round icons. */
export function UzFlagIcon({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full",
        className,
      )}
      aria-hidden
    >
      <img
        src="/images/payments/uz.svg"
        alt=""
        className="h-full w-full object-contain"
        draggable={false}
      />
    </span>
  );
}

/** Official Click mark (from nikovella assets) — bare logo, no box. */
export function ClickIcon({ className }: { className?: string }) {
  return (
    <span
      className={cn("flex h-9 w-9 shrink-0 items-center justify-center", className)}
      aria-hidden
    >
      <img
        src="/images/payments/click.svg"
        alt=""
        className="h-5 w-auto max-w-[2.25rem] object-contain"
        draggable={false}
      />
    </span>
  );
}

/** Official Payme mark (from nikovella assets) — bare logo, no box. */
export function PaymeIcon({ className }: { className?: string }) {
  return (
    <span
      className={cn("flex h-9 w-9 shrink-0 items-center justify-center", className)}
      aria-hidden
    >
      <img
        src="/images/payments/payme.svg"
        alt=""
        className="h-4 w-auto max-w-[2.25rem] object-contain"
        draggable={false}
      />
    </span>
  );
}

export function PaymentMethodIcon({
  id,
  className,
}: {
  id: PaymentMethodId;
  className?: string;
}) {
  if (id === "click") return <ClickIcon className={className} />;
  if (id === "payme") return <PaymeIcon className={className} />;
  return <UzFlagIcon className={className} />;
}

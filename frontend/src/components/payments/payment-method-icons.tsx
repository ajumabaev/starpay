import type { ReactNode } from "react";

import type { PaymentMethodId } from "@/lib/payment-methods";
import { cn } from "@/lib/cn";

/** Trailing brand mark: circle (flag) or wide wordmark (Click / Payme). */
function IconSlot({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn("flex h-9 shrink-0 items-center justify-end", className)}
      aria-hidden
    >
      {children}
    </span>
  );
}

/** Circular Uzbekistan flag — fills a 36×36 disk. */
export function UzFlagIcon({ className }: { className?: string }) {
  return (
    <IconSlot className={cn("w-9 overflow-hidden rounded-full", className)}>
      <img
        src="/images/payments/uz.svg"
        alt=""
        className="h-9 w-9 object-cover"
        draggable={false}
      />
    </IconSlot>
  );
}

/**
 * Full Click wordmark (mark + CLICK text), same height band as Card/Payme.
 * Wider slot so the logo isn't crushed into a circle.
 */
export function ClickIcon({ className }: { className?: string }) {
  const imgClass = "h-7 w-auto max-h-9 object-contain object-right";
  return (
    <IconSlot className={cn("w-[4.75rem]", className)}>
      <img
        src="/images/payments/click-light.svg"
        alt=""
        className={cn(imgClass, "dark:hidden")}
        draggable={false}
      />
      <img
        src="/images/payments/click.svg"
        alt=""
        className={cn(imgClass, "hidden dark:block")}
        draggable={false}
      />
    </IconSlot>
  );
}

/**
 * Payme wordmark — same height / right-align as Click for visual balance.
 */
export function PaymeIcon({ className }: { className?: string }) {
  const imgClass = "h-7 w-auto max-h-9 object-contain object-right";
  return (
    <IconSlot className={cn("w-[4.75rem]", className)}>
      <img
        src="/images/payments/payme-light.svg"
        alt=""
        className={cn(imgClass, "dark:hidden")}
        draggable={false}
      />
      <img
        src="/images/payments/payme.svg"
        alt=""
        className={cn(imgClass, "hidden dark:block")}
        draggable={false}
      />
    </IconSlot>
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

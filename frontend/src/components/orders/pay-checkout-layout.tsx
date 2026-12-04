import type { ReactNode } from "react";

import { DesktopInlineCta } from "@/components/layout/desktop-inline-cta";
import { cn } from "@/lib/cn";

/** Mobile: amount, card, warning stacked. Desktop: card left, amount + warning right. */
export function PayCheckoutLayout({
  amount,
  card,
  warning,
}: {
  amount: ReactNode;
  card?: ReactNode;
  warning: ReactNode;
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-8",
        card
          ? "lg:grid lg:grid-cols-[minmax(0,28rem)_minmax(0,1fr)] lg:items-center lg:gap-8"
          : undefined,
      )}
    >
      {card ? (
        <div className="contents lg:col-start-2 lg:row-start-1 lg:flex lg:flex-col lg:gap-6">
          <div className="order-1 flex flex-col items-center gap-2 lg:order-none lg:items-start">
            {amount}
          </div>
          <div className="order-3 lg:order-none">{warning}</div>
          <DesktopInlineCta />
        </div>
      ) : (
        <>
          <div className="flex flex-col items-center gap-2">{amount}</div>
          <div>{warning}</div>
        </>
      )}
      {card ? (
        <div className="order-2 min-w-0 lg:order-none lg:col-start-1 lg:row-start-1">{card}</div>
      ) : null}
    </div>
  );
}

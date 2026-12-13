"use client";

import { CrownIcon } from "@/components/icons/crown-icon";
import { cn } from "@/lib/cn";

type Props = {
  label: string;
  value: string;
  inputId?: string;
};

export function InventoryPremiumPeriodField({
  label,
  value,
  inputId = "starpay-inventory-premium-period",
}: Props) {
  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-2">
        <label htmlFor={inputId} className="px-0.5 text-[12.5px] font-semibold text-foreground">
          {label}
        </label>
      </div>
      <div className="relative">
        <span className="pointer-events-none absolute left-5 top-1/2 flex h-[22px] w-[22px] -translate-y-1/2 items-center justify-center text-primary">
          <CrownIcon className="h-[18px] w-[18px]" color="currentColor" />
        </span>
        <input
          id={inputId}
          type="text"
          readOnly
          tabIndex={-1}
          aria-readonly
          value={value}
          onMouseDown={(e) => e.preventDefault()}
          className={cn(
            "starpay-field h-12 w-full cursor-default rounded-full border border-border bg-surface",
            "pl-14 pr-3 text-[12.5px] font-medium text-foreground",
            "outline-none focus:border-border focus:outline-none focus:ring-0",
          )}
        />
      </div>
    </section>
  );
}
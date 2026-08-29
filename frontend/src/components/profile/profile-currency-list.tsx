"use client";

import { Check } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { getCurrencyDisplayLabel } from "@/lib/currency-labels";
import { APP_CURRENCIES, type AppCurrencyId } from "@/lib/i18n/locale";
import { cn } from "@/lib/cn";

type ProfileCurrencyListProps = {
  className?: string;
  variant?: "surface" | "sheet";
  onSelected?: () => void;
};

export function ProfileCurrencyList({
  className,
  variant = "surface",
  onSelected,
}: ProfileCurrencyListProps) {
  const { locale } = useAuth();
  const { currencyId, setCurrency } = useAppCurrency();

  const select = (id: AppCurrencyId) => {
    void setCurrency(id);
    onSelected?.();
  };

  if (variant === "sheet") {
    return (
      <div className={cn("flex flex-col gap-2 pb-1 pt-1", className)} role="listbox" aria-label="Currency">
        {APP_CURRENCIES.map((id) => {
          const isActive = id === currencyId;

          return (
            <button
              key={id}
              type="button"
              role="option"
              aria-selected={isActive}
              onClick={() => select(id as AppCurrencyId)}
              className={cn(
                "flex h-12 w-full items-center gap-3 rounded-full px-4 text-left transition",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isActive
                  ? "!border !border-solid !border-primary bg-primary/15"
                  : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
              )}
            >
              <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                {getCurrencyDisplayLabel(locale, id)}
              </span>
              {isActive ? (
                <Check size={18} weight="bold" className="shrink-0 text-primary" aria-hidden />
              ) : (
                <span className="h-[18px] w-[18px] shrink-0" aria-hidden />
              )}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div
      className={cn(
        "divide-y divide-border-subtle overflow-hidden rounded-[12px] bg-surface",
        className,
      )}
    >
      {APP_CURRENCIES.map((id) => {
        const isActive = id === currencyId;

        return (
          <button
            key={id}
            type="button"
            onClick={() => select(id as AppCurrencyId)}
            className={cn(
              "flex h-12 w-full items-center justify-between px-4 text-sm font-medium",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
              isActive ? "bg-nav-active text-foreground" : "text-foreground hover:bg-surface-hover",
            )}
          >
            <span>{getCurrencyDisplayLabel(locale, id)}</span>
            {isActive ? <Check size={18} weight="bold" aria-hidden /> : null}
          </button>
        );
      })}
    </div>
  );
}

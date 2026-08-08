"use client";

import { Check } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { getCurrencyDisplayLabel } from "@/lib/currency-labels";
import { APP_CURRENCIES, type AppCurrencyId } from "@/lib/i18n/locale";
import { cn } from "@/lib/cn";

export function ProfileCurrencyList({ className }: { className?: string }) {
  const { locale } = useAuth();
  const { currencyId, setCurrency } = useAppCurrency();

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
            onClick={() => void setCurrency(id as AppCurrencyId)}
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

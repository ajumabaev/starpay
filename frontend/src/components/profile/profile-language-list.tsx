"use client";

import { Check } from "@phosphor-icons/react";

import { useAppLanguage } from "@/lib/hooks/use-app-language";
import { APP_LANGUAGES, type AppLanguageId } from "@/lib/i18n/locale";
import { cn } from "@/lib/cn";

export function ProfileLanguageList({ className }: { className?: string }) {
  const { languageId, setLanguage } = useAppLanguage();

  return (
    <div
      className={cn(
        "divide-y divide-border-subtle overflow-hidden rounded-[12px] bg-surface",
        className,
      )}
    >
      {APP_LANGUAGES.map((language) => {
        const isActive = language.id === languageId;

        return (
          <button
            key={language.id}
            type="button"
            onClick={() => void setLanguage(language.id as AppLanguageId)}
            className={cn(
              "flex h-12 w-full items-center justify-between px-4 text-sm font-medium",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
              isActive ? "bg-nav-active text-foreground" : "text-foreground hover:bg-surface-hover",
            )}
          >
            <span>{language.label}</span>
            {isActive ? <Check size={18} weight="bold" aria-hidden /> : null}
          </button>
        );
      })}
    </div>
  );
}

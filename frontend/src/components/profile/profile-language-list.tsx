"use client";

import { Check } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { useAppLanguage } from "@/lib/hooks/use-app-language";
import { getLanguagePickerLabel } from "@/lib/language-labels";
import { APP_LANGUAGES, type AppLanguageId } from "@/lib/i18n/locale";
import { cn } from "@/lib/cn";

type ProfileLanguageListProps = {
  className?: string;
  variant?: "surface" | "sheet";
  onSelected?: () => void;
};

export function ProfileLanguageList({
  className,
  variant = "surface",
  onSelected,
}: ProfileLanguageListProps) {
  const { locale } = useAuth();
  const { languageId, setLanguage } = useAppLanguage();

  const select = (id: AppLanguageId) => {
    void setLanguage(id);
    onSelected?.();
  };

  if (variant === "sheet") {
    return (
      <div className={cn("flex flex-col gap-2 pb-1 pt-1", className)} role="listbox" aria-label="Language">
        {APP_LANGUAGES.map((language) => {
          const isActive = language.id === languageId;

          return (
            <button
              key={language.id}
              type="button"
              role="option"
              aria-selected={isActive}
              onClick={() => select(language.id as AppLanguageId)}
              className={cn(
                "flex h-12 w-full items-center gap-3 rounded-full px-4 text-left transition",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isActive
                  ? "!border !border-solid !border-primary bg-primary/15"
                  : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
              )}
            >
              <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                {getLanguagePickerLabel(language.id, locale)}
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
      {APP_LANGUAGES.map((language) => {
        const isActive = language.id === languageId;

        return (
          <button
            key={language.id}
            type="button"
            onClick={() => select(language.id as AppLanguageId)}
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

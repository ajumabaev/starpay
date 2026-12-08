"use client";

import { Check } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { APP_THEME_MODES, type AppThemeMode } from "@/lib/app-theme";
import { cn } from "@/lib/cn";
import { useAppTheme } from "@/lib/hooks/use-app-theme";
import { getThemeLabel } from "@/lib/theme-labels";

type ProfileThemeListProps = {
  className?: string;
  variant?: "surface" | "sheet";
  onSelected?: () => void;
};

export function ProfileThemeList({
  className,
  variant = "surface",
  onSelected,
}: ProfileThemeListProps) {
  const { locale } = useAuth();
  const { themeId, setTheme } = useAppTheme();

  const select = (id: AppThemeMode) => {
    void setTheme(id);
    onSelected?.();
  };

  if (variant === "sheet") {
    return (
      <div className={cn("flex flex-col gap-2 pb-1 pt-1", className)} role="listbox" aria-label="Theme">
        {APP_THEME_MODES.map((mode) => {
          const isActive = mode === themeId;
          return (
            <button
              key={mode}
              type="button"
              role="option"
              aria-selected={isActive}
              onClick={() => select(mode)}
              className={cn(
                "flex h-12 w-full items-center gap-3 rounded-full px-4 text-left transition",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isActive
                  ? "!border !border-solid !border-primary bg-primary/15"
                  : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
              )}
            >
              <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                {getThemeLabel(mode, locale)}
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
      {APP_THEME_MODES.map((mode) => {
        const isActive = mode === themeId;
        return (
          <button
            key={mode}
            type="button"
            onClick={() => select(mode)}
            className={cn(
              "flex h-12 w-full items-center gap-3 px-4 text-left text-[13px] font-semibold",
              isActive ? "text-primary" : "text-foreground hover:bg-surface-hover",
            )}
          >
            <span className="min-w-0 flex-1 truncate">{getThemeLabel(mode, locale)}</span>
            {isActive ? <Check size={18} weight="bold" className="shrink-0 text-primary" /> : null}
          </button>
        );
      })}
    </div>
  );
}
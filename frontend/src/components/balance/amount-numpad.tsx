"use client";

import { Backspace } from "@phosphor-icons/react";

import { cn } from "@/lib/cn";

const KEYS = [
  ["1", "2", "3"],
  ["4", "5", "6"],
  ["7", "8", "9"],
  ["", "0", "back"],
] as const;

/** On-screen numeric keypad for Stars amount entry. */
export function AmountNumpad({
  onDigit,
  onBackspace,
  className,
  disabled = false,
}: {
  onDigit: (digit: string) => void;
  onBackspace: () => void;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <div
      className={cn(
        "mx-auto grid w-full max-w-sm grid-cols-3 gap-y-1",
        disabled && "pointer-events-none opacity-40",
        className,
      )}
      role="group"
      aria-label="Keypad"
      aria-disabled={disabled || undefined}
    >
      {KEYS.flat().map((key, index) => {
        if (key === "") {
          return <div key={`empty-${index}`} className="h-14" />;
        }
        if (key === "back") {
          return (
            <button
              key="back"
              type="button"
              disabled={disabled}
              onClick={onBackspace}
              className={cn(
                "flex h-14 items-center justify-center rounded-full",
                "text-foreground transition-colors active:bg-surface-elevated",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
              aria-label="Backspace"
            >
              <Backspace className="h-7 w-7" weight="regular" />
            </button>
          );
        }
        return (
          <button
            key={key}
            type="button"
            disabled={disabled}
            onClick={() => onDigit(key)}
            className={cn(
              "flex h-14 items-center justify-center rounded-full",
              "text-[1.75rem] font-medium tabular-nums leading-none text-foreground",
              "transition-colors active:bg-surface-elevated",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            {key}
          </button>
        );
      })}
    </div>
  );
}

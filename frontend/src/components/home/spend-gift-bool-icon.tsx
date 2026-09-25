"use client";

import { Check, X } from "@phosphor-icons/react";

import { cn } from "@/lib/cn";

/** Green tick / red cross in a tinted box — anonymous flag display. */
export function SpendGiftBoolIcon({ on, label }: { on: boolean; label: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-7 w-7 items-center justify-center rounded-full",
        on ? "bg-emerald-500/15 text-emerald-500" : "bg-red-500/15 text-red-500",
      )}
      role="img"
      aria-label={label}
    >
      {on ? <Check size={16} weight="bold" aria-hidden /> : <X size={16} weight="bold" aria-hidden />}
    </span>
  );
}

"use client";

import { Minus, Plus } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";

import { cn } from "@/lib/cn";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";

type Props = {
  label: string;
  value: number;
  min?: number;
  max: number;
  disabled?: boolean;
  onChange: (next: number) => void;
  hint?: string;
};

function clamp(n: number, min: number, max: number) {
  return Math.min(Math.max(Math.floor(n), min), max);
}

export function InventoryPremiumQuantityField({
  label,
  value,
  min = 1,
  max,
  disabled = false,
  onChange,
  hint,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const anchorRef = useRef(value);

  const locked = disabled || max < min;
  const display = locked && max < min ? min : clamp(value, min, max);

  useEffect(() => {
    if (editing) return;
    anchorRef.current = display;
    setDraft("");
  }, [display, editing]);

  const push = useCallback(
    (next: number) => {
      const clamped = clamp(next, min, max);
      anchorRef.current = clamped;
      if (clamped !== value) onChange(clamped);
      return clamped;
    },
    [max, min, onChange, value],
  );

  const step = useCallback(
    (delta: number) => {
      const next = push(display + delta);
      if (editing) setDraft(formatInteger(next));
    },
    [display, editing, push],
  );

  const commitDraft = useCallback(() => {
    const trimmed = stripGrouping(draft).trim();
    if (!trimmed) push(min);
    else {
      const parsed = Number(trimmed);
      push(Number.isFinite(parsed) ? parsed : min);
    }
    setEditing(false);
    setDraft("");
  }, [draft, min, push]);

  const onFocus = useCallback(() => {
    if (locked) return;
    anchorRef.current = display;
    setDraft(formatInteger(display));
    setEditing(true);
  }, [display, locked]);

  const onDraftChange = useCallback(
    (raw: string) => {
      const next = applyIntegerInput(raw);
      setDraft(next);
      const digits = stripGrouping(next);
      if (!digits) return;
      const n = Number(digits);
      if (Number.isFinite(n) && n >= min && n <= max) push(n);
    },
    [max, min, push],
  );

  const inputValue = editing ? draft : formatInteger(display);
  const minusDisabled = locked || display <= min;
  const plusDisabled = locked || display >= max;

  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="px-0.5 text-[12.5px] font-semibold text-foreground">{label}</p>
        {hint ? (
          <p className="truncate text-[11px] font-medium text-muted">{hint}</p>
        ) : null}
      </div>
      <div
        className={cn(
          "flex h-12 w-full items-center gap-1 rounded-full border border-border bg-surface pl-4 pr-2",
          locked && "pointer-events-none opacity-50",
        )}
      >
        <input
          type="text"
          inputMode="numeric"
          autoComplete="off"
          aria-label={label}
          disabled={locked}
          value={inputValue}
          onFocus={onFocus}
          onChange={(e) => onDraftChange(e.target.value)}
          onBlur={() => {
            if (editing) commitDraft();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commitDraft();
              (e.target as HTMLInputElement).blur();
            }
          }}
          className={cn(
            "min-w-0 flex-1 bg-transparent p-0 text-left text-[15px] font-semibold tabular-nums text-foreground",
            "outline-none ring-0 focus:outline-none focus:ring-0",
          )}
        />
        <button
          type="button"
          aria-label="-"
          disabled={minusDisabled}
          onClick={() => step(-1)}
          className={cn(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-foreground transition",
            "disabled:opacity-40",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          <Minus size={16} weight="bold" />
        </button>
        <button
          type="button"
          aria-label="+"
          disabled={plusDisabled}
          onClick={() => step(1)}
          className={cn(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-foreground transition",
            "disabled:opacity-40",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          <Plus size={16} weight="bold" />
        </button>
      </div>
    </section>
  );
}
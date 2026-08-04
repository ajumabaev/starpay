"use client";

import { useCallback, useEffect, useRef, type FocusEvent } from "react";
import { MagnifyingGlass, X } from "@phosphor-icons/react";

import { cn } from "@/lib/cn";

export type SearchBarMode = "icon" | "expanded";

interface SearchBarProps {
  value: string;
  onChange: (value: string) => void;
  mode?: SearchBarMode;
  onModeChange?: (mode: SearchBarMode) => void;
  placeholder?: string;
  label?: string;
  clearLabel?: string;
  openLabel?: string;
  closeLabel?: string;
  className?: string;
}

export function SearchBar({
  value,
  onChange,
  mode = "icon",
  onModeChange,
  placeholder = "Search",
  label = "Search",
  clearLabel = "Clear search",
  openLabel = "Open search",
  closeLabel = "Close search",
  className,
}: SearchBarProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  const collapse = useCallback(() => onModeChange?.("icon"), [onModeChange]);
  const expand = useCallback(() => onModeChange?.("expanded"), [onModeChange]);

  useEffect(() => {
    if (mode !== "expanded") return;
    // Only autofocus when opening from the icon button (empty start).
    if (!value.trim() && document.activeElement !== inputRef.current) {
      inputRef.current?.focus();
    }
  }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps -- intentional: focus only on expand

  useEffect(() => {
    if (mode !== "expanded") return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      inputRef.current?.blur();
      if (!value.trim()) collapse();
    };

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [mode, collapse, value]);

  if (mode === "icon") {
    return (
      <div ref={rootRef} className={cn("shrink-0", className)}>
        <button
          type="button"
          onClick={expand}
          aria-label={openLabel}
          aria-expanded={false}
          className={cn(
            "inline-flex h-10 w-10 items-center justify-center rounded-[6px] bg-header text-foreground",
            "border border-border",
            "hover:bg-nav-active focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          <MagnifyingGlass size={20} weight="regular" aria-hidden />
        </button>
      </div>
    );
  }

  const handleBlur = (event: FocusEvent<HTMLInputElement>) => {
    const next = event.relatedTarget as Node | null;
    if (next && rootRef.current?.contains(next)) return;
    if (!value.trim()) collapse();
  };

  const handleDismiss = () => {
    if (value) {
      onChange("");
      if (document.activeElement === inputRef.current) {
        inputRef.current?.focus();
        return;
      }
      collapse();
      return;
    }
    collapse();
  };

  return (
    <div ref={rootRef} className={cn("min-w-0 w-full flex-1", className)}>
      <label className="relative flex h-10 w-full min-w-0 items-center">
        <span className="sr-only">{label}</span>
        <MagnifyingGlass
          size={18}
          className="pointer-events-none absolute left-3 text-muted-foreground"
          aria-hidden
        />
        <input
          ref={inputRef}
          type="search"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onBlur={handleBlur}
          placeholder={placeholder}
          className={cn(
            "starpay-field h-full w-full min-w-0 rounded-[6px]",
            "border border-border pl-10 pr-10 text-sm",
            "outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "[&::-webkit-search-cancel-button]:hidden [&::-webkit-search-decoration]:hidden",
          )}
        />
        <button
          type="button"
          onClick={handleDismiss}
          className={cn(
            "absolute right-3 flex items-center justify-center text-muted-foreground",
            "hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
          aria-label={value ? clearLabel : closeLabel}
        >
          <X size={16} aria-hidden />
        </button>
      </label>
    </div>
  );
}

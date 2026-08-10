"use client";

import { ArrowDown, ArrowUp, Check } from "@phosphor-icons/react";

import { NftFacetOptionsList } from "@/components/nfts/nft-facet-options-list";
import { ActionSheet } from "@/components/ui/action-sheet";
import { cn } from "@/lib/cn";

export type FacetOption = {
  value: string;
  label: string;
  /** Optional trailing glyph (used by sort-by-number). */
  endIcon?: "up" | "down";
};

type RadioProps = {
  mode?: "radio";
  open: boolean;
  onClose: () => void;
  title: string;
  options: FacetOption[];
  value: string;
  onSelect: (value: string) => void;
  loading?: boolean;
  emptyLabel?: string;
  /** Sheet max-height (% of viewport). */
  maxHeight?: string;
};

type CheckboxProps = {
  mode: "checkbox";
  open: boolean;
  onClose: () => void;
  title: string;
  options: FacetOption[];
  values: string[];
  onChange: (values: string[]) => void;
  loading?: boolean;
  emptyLabel: string;
  /** Sheet max-height (% of viewport). */
  maxHeight?: string;
};

type Props = RadioProps | CheckboxProps;

function SortDirectionIcon({ kind }: { kind?: "up" | "down" }) {
  if (kind === "up") {
    return <ArrowUp size={15} weight="bold" className="shrink-0 text-muted-foreground" aria-hidden />;
  }
  if (kind === "down") {
    return <ArrowDown size={15} weight="bold" className="shrink-0 text-muted-foreground" aria-hidden />;
  }
  return null;
}

function CheckBox({ checked }: { checked: boolean }) {
  return (
    <span
      className={cn(
        "flex h-5 w-5 shrink-0 items-center justify-center rounded-[6px] border transition",
        checked ? "border-primary bg-primary text-primary-foreground" : "border-border bg-surface",
      )}
      aria-hidden
    >
      {checked ? <Check size={14} weight="bold" /> : null}
    </span>
  );
}

/** ActionSheet for NFT catalog facets (checkbox) or sort (radio). */
export function NftFacetSheet(props: Props) {
  const { open, onClose, title, options, loading = false } = props;
  const isCheckbox = props.mode === "checkbox";
  const emptyLabel = props.emptyLabel || "";
  // Sort is shorter; facet pickers need more room for long option lists.
  const maxHeight = props.maxHeight || (isCheckbox ? "72%" : "58%");

  return (
    <ActionSheet
      open={open}
      onClose={onClose}
      title={title}
      maxHeight={maxHeight}
      fill
      bodyScroll={false}
    >
      <NftFacetOptionsList
        total={options.length}
        loading={loading}
        emptyLabel={emptyLabel}
        layout="fill"
      >
        {(visibleCount) =>
          options.slice(0, visibleCount).map((opt) => {
            if (isCheckbox) {
              const checked = props.values.includes(opt.value);
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="checkbox"
                  aria-checked={checked}
                  onClick={() => {
                    const next = checked
                      ? props.values.filter((v) => v !== opt.value)
                      : [...props.values, opt.value];
                    props.onChange(next);
                  }}
                  className={cn(
                    "flex h-12 w-full shrink-0 items-center gap-3 rounded-full px-4 text-left transition",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    checked
                      ? "!border !border-solid !border-primary bg-primary/15"
                      : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
                  )}
                >
                  <CheckBox checked={checked} />
                  <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                    {opt.label}
                  </span>
                </button>
              );
            }

            const active = props.value === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => {
                  props.onSelect(opt.value);
                  onClose();
                }}
                className={cn(
                  "flex h-12 w-full shrink-0 items-center gap-3 rounded-full px-4 text-left transition",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "!border !border-solid !border-primary bg-primary/15"
                    : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
                )}
              >
                <span className="flex min-w-0 flex-1 items-center gap-1.5 truncate text-[13px] font-semibold text-foreground">
                  <span className="truncate">{opt.label}</span>
                  <SortDirectionIcon kind={opt.endIcon} />
                </span>
                {active ? (
                  <Check size={18} weight="bold" className="shrink-0 text-primary" aria-hidden />
                ) : (
                  <span className="h-[18px] w-[18px] shrink-0" aria-hidden />
                )}
              </button>
            );
          })
        }
      </NftFacetOptionsList>
    </ActionSheet>
  );
}

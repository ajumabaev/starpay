"use client";

import { CaretDown, Check } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import type { FacetOption } from "@/components/nfts/nft-facet-sheet";
import { NftFacetOptionsList } from "@/components/nfts/nft-facet-options-list";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

export type NftFilterDraft = {
  collection: string[];
  model: string[];
  backdrop: string[];
  symbol: string[];
};

type SectionId = "collection" | "model" | "backdrop" | "symbol";

type Props = {
  open: boolean;
  onClose: () => void;
  title: string;
  applyLabel: string;
  resetLabel: string;
  emptyLabel: string;
  labels: {
    collection: string;
    model: string;
    backdrop: string;
    symbol: string;
  };
  facets: {
    collections: FacetOption[];
    models: FacetOption[];
    backdrops: FacetOption[];
    symbols: FacetOption[];
  };
  loading?: boolean;
  /** Committed filter values — draft resets to these when sheet opens. */
  value: NftFilterDraft;
  onApply: (next: NftFilterDraft) => void;
  /** Sheet max-height (% of viewport). Default 85%. */
  maxHeight?: string;
};

function summary(selected: string[], options: FacetOption[]): string {
  if (!selected.length) return "";
  if (selected.length === 1) {
    return options.find((o) => o.value === selected[0])?.label || selected[0];
  }
  const first = options.find((o) => o.value === selected[0])?.label || selected[0];
  return `${first} +${selected.length - 1}`;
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

/**
 * Full filters ActionSheet: accordion sections (one open at a time),
 * checkbox multi-select, Reset + Apply. Closing without Apply discards draft.
 */
export function NftFilterSheet({
  open,
  onClose,
  title,
  applyLabel,
  resetLabel,
  emptyLabel,
  labels,
  facets,
  loading = false,
  value,
  onApply,
  maxHeight = "85%",
}: Props) {
  const [draft, setDraft] = useState<NftFilterDraft>(value);
  const [expanded, setExpanded] = useState<SectionId | null>(null);

  useEffect(() => {
    if (!open) return;
    setDraft({
      collection: [...value.collection],
      model: [...value.model],
      backdrop: [...value.backdrop],
      symbol: [...value.symbol],
    });
    setExpanded(null);
    // Sync draft only when the sheet opens — closing must not mutate committed filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: open edge only
  }, [open]);

  const toggleSection = (id: SectionId) => {
    setExpanded((prev) => (prev === id ? null : id));
  };

  const toggleValue = (key: keyof NftFilterDraft, opt: string) => {
    setDraft((prev) => {
      const cur = prev[key];
      const next = cur.includes(opt) ? cur.filter((v) => v !== opt) : [...cur, opt];
      return { ...prev, [key]: next };
    });
  };

  const sections: {
    id: SectionId;
    key: keyof NftFilterDraft;
    label: string;
    options: FacetOption[];
  }[] = [
    { id: "collection", key: "collection", label: labels.collection, options: facets.collections },
    { id: "model", key: "model", label: labels.model, options: facets.models },
    { id: "backdrop", key: "backdrop", label: labels.backdrop, options: facets.backdrops },
    { id: "symbol", key: "symbol", label: labels.symbol, options: facets.symbols },
  ];

  return (
    <ActionSheet
      open={open}
      onClose={onClose}
      title={title}
      maxHeight={maxHeight}
      fill
      bodyScroll={false}
    >
      <div className="flex h-full min-h-0 flex-col">
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden pt-1">
          {sections.map((section) => {
            const isOpen = expanded === section.id;
            const selected = draft[section.key];
            const selectedSummary = summary(selected, section.options);
            return (
              <div
                key={section.id}
                className={cn(
                  "flex min-h-0 flex-col border-b border-border last:border-b-0",
                  isOpen && "min-h-0 flex-1",
                )}
              >
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => toggleSection(section.id)}
                  className="flex h-12 w-full shrink-0 items-center gap-2 px-1 text-left"
                >
                  <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                    {section.label}
                  </span>
                  {selectedSummary ? (
                    <span className="max-w-[45%] truncate text-[12px] font-medium text-muted-foreground">
                      {selectedSummary}
                    </span>
                  ) : null}
                  <CaretDown
                    size={16}
                    weight="bold"
                    className={cn(
                      "shrink-0 text-muted transition-transform",
                      isOpen && "rotate-180",
                    )}
                    aria-hidden
                  />
                </button>
                {isOpen ? (
                  <div className="min-h-0 flex-1 pb-2.5">
                    <NftFacetOptionsList
                      total={section.options.length}
                      loading={loading}
                      emptyLabel={emptyLabel}
                      layout="fill"
                    >
                      {(visibleCount) =>
                        section.options.slice(0, visibleCount).map((opt) => {
                          const checked = selected.includes(opt.value);
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              role="checkbox"
                              aria-checked={checked}
                              onClick={() => toggleValue(section.key, opt.value)}
                              className={cn(
                                "flex h-11 w-full shrink-0 items-center gap-3 rounded-full px-3 text-left transition",
                                checked ? "bg-primary/15" : "hover:bg-surface-hover",
                              )}
                            >
                              <CheckBox checked={checked} />
                              <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">
                                {opt.label}
                              </span>
                            </button>
                          );
                        })
                      }
                    </NftFacetOptionsList>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>

        <div className="mt-3 flex shrink-0 gap-2">
          <Button
            type="button"
            variant="ghost"
            className="flex-1"
            onClick={() =>
              setDraft({ collection: [], model: [], backdrop: [], symbol: [] })
            }
          >
            {resetLabel}
          </Button>
          <Button
            type="button"
            variant="primary"
            className="flex-1"
            onClick={() => {
              onApply(draft);
              onClose();
            }}
          >
            {applyLabel}
          </Button>
        </div>
      </div>
    </ActionSheet>
  );
}

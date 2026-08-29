"use client";

import {
  ArrowsDownUp,
  CaretDown,
  Funnel,
  MagnifyingGlass,
  X,
} from "@phosphor-icons/react";
import { useMemo, useState, type ReactNode } from "react";

import { NftFacetSheet, type FacetOption } from "@/components/nfts/nft-facet-sheet";
import { NftFilterSheet } from "@/components/nfts/nft-filter-sheet";
import { HorizontalScrollFade } from "@/components/ui/horizontal-scroll-fade";
import { cn } from "@/lib/cn";
import type { dictionaries } from "@/lib/i18n";

export type NftSortId =
  | "mix"
  | "price_asc"
  | "price_desc"
  | "newest"
  | "oldest"
  | "num_asc"
  | "num_desc";

export type NftCatalogFilters = {
  q: string;
  sort: NftSortId;
  collection: string[];
  model: string[];
  backdrop: string[];
  symbol: string[];
};

export type NftCatalogFacets = {
  collections: FacetOption[];
  models: FacetOption[];
  backdrops: FacetOption[];
  symbols: FacetOption[];
};

type Dict = (typeof dictionaries)["en"];

type SheetKind = "sort" | "collection" | "model" | "backdrop" | "symbol" | "filters" | null;

type Props = {
  t: Dict;
  filters: NftCatalogFilters;
  facets: NftCatalogFacets;
  facetsLoading?: boolean;
  onChange: (next: Partial<NftCatalogFilters>) => void;
};

function IconBtn({
  label,
  active,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className={cn(
        "flex h-12 w-12 shrink-0 items-center justify-center rounded-full border border-border bg-surface",
        "text-foreground transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        active && "border-primary bg-primary/15 text-primary",
      )}
    >
      {children}
    </button>
  );
}

function ChipBtn({
  label,
  active,
  onClick,
}: {
  label: string;
  active?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-12 shrink-0 items-center gap-1.5 rounded-full border border-border bg-surface pl-3.5 pr-2.5",
        "text-[12.5px] font-semibold text-foreground transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        active && "border-primary bg-primary/15 text-primary",
      )}
    >
      <span className="max-w-[8.5rem] truncate">{label}</span>
      <CaretDown size={14} weight="bold" className="shrink-0 opacity-70" aria-hidden />
    </button>
  );
}

function chipLabel(
  selected: string[],
  options: FacetOption[],
  fallback: string,
): string {
  if (!selected.length) return fallback;
  if (selected.length === 1) {
    return options.find((o) => o.value === selected[0])?.label || selected[0];
  }
  return `${fallback} · ${selected.length}`;
}

export function NftCatalogToolbar({ t, filters, facets, facetsLoading = false, onChange }: Props) {
  const [sheet, setSheet] = useState<SheetKind>(null);
  const activeFilterCount =
    filters.collection.length +
    filters.model.length +
    filters.backdrop.length +
    filters.symbol.length;

  const sortOptions: FacetOption[] = useMemo(
    () => [
      { value: "mix", label: t.nftsSortMix },
      { value: "price_asc", label: t.nftsSortPriceAsc },
      { value: "price_desc", label: t.nftsSortPriceDesc },
      { value: "newest", label: t.nftsSortNewest },
      { value: "oldest", label: t.nftsSortOldest },
      { value: "num_asc", label: t.nftsSortNumAsc, endIcon: "up" },
      { value: "num_desc", label: t.nftsSortNumDesc, endIcon: "down" },
    ],
    [t],
  );

  return (
    <div className="flex flex-col gap-2.5" data-onboard="nfts-toolbar">
      <div className="flex items-center gap-2">
        <div className="relative min-w-0 flex-1">
          <span className="pointer-events-none absolute left-5 top-1/2 flex h-[22px] w-[22px] -translate-y-1/2 items-center justify-center text-muted">
            <MagnifyingGlass size={18} weight="regular" aria-hidden />
          </span>
          <input
            className={cn(
              "starpay-field h-12 w-full rounded-full border border-border bg-surface",
              "pl-14 text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
              filters.q.trim() ? "pr-10" : "pr-3",
            )}
            value={filters.q}
            onChange={(e) => onChange({ q: e.target.value })}
            placeholder={t.nftsSearchPlaceholder}
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
            aria-label={t.nftsSearchPlaceholder}
          />
          {filters.q.trim() ? (
            <button
              type="button"
              aria-label={t.clearInput}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onChange({ q: "" })}
              className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
            >
              <X size={18} weight="bold" aria-hidden />
            </button>
          ) : null}
        </div>
        <IconBtn
          label={t.nftsSort}
          active={filters.sort !== "mix"}
          onClick={() => setSheet("sort")}
        >
          <ArrowsDownUp size={20} weight="bold" aria-hidden />
        </IconBtn>
      </div>

      <div className="flex items-center gap-2">
        <IconBtn
          label={t.nftsFilter}
          active={activeFilterCount > 0}
          onClick={() => setSheet("filters")}
        >
          <Funnel size={20} weight={activeFilterCount > 0 ? "fill" : "regular"} aria-hidden />
        </IconBtn>
        <HorizontalScrollFade className="min-w-0 flex-1 gap-2 pb-0.5">
          <ChipBtn
            label={chipLabel(filters.collection, facets.collections, t.nftsFilterCollection)}
            active={filters.collection.length > 0}
            onClick={() => setSheet("collection")}
          />
          <ChipBtn
            label={chipLabel(filters.model, facets.models, t.nftsFilterModel)}
            active={filters.model.length > 0}
            onClick={() => setSheet("model")}
          />
          <ChipBtn
            label={chipLabel(filters.backdrop, facets.backdrops, t.nftsFilterBackdrop)}
            active={filters.backdrop.length > 0}
            onClick={() => setSheet("backdrop")}
          />
          <ChipBtn
            label={chipLabel(filters.symbol, facets.symbols, t.nftsFilterSymbol)}
            active={filters.symbol.length > 0}
            onClick={() => setSheet("symbol")}
          />
        </HorizontalScrollFade>
      </div>

      <NftFacetSheet
        open={sheet === "sort"}
        onClose={() => setSheet(null)}
        title={t.nftsSort}
        options={sortOptions}
        value={filters.sort}
        onSelect={(v) => onChange({ sort: (v || "mix") as NftSortId })}
        maxHeight="58%"
      />
      <NftFacetSheet
        mode="checkbox"
        open={sheet === "collection"}
        onClose={() => setSheet(null)}
        title={t.nftsFilterCollection}
        options={facets.collections}
        values={filters.collection}
        onChange={(collection) => onChange({ collection })}
        loading={facetsLoading}
        emptyLabel={t.nftsFacetEmpty}
        maxHeight="74%"
      />
      <NftFacetSheet
        mode="checkbox"
        open={sheet === "model"}
        onClose={() => setSheet(null)}
        title={t.nftsFilterModel}
        options={facets.models}
        values={filters.model}
        onChange={(model) => onChange({ model })}
        loading={facetsLoading}
        emptyLabel={t.nftsFacetEmpty}
        maxHeight="72%"
      />
      <NftFacetSheet
        mode="checkbox"
        open={sheet === "backdrop"}
        onClose={() => setSheet(null)}
        title={t.nftsFilterBackdrop}
        options={facets.backdrops}
        values={filters.backdrop}
        onChange={(backdrop) => onChange({ backdrop })}
        loading={facetsLoading}
        emptyLabel={t.nftsFacetEmpty}
        maxHeight="70%"
      />
      <NftFacetSheet
        mode="checkbox"
        open={sheet === "symbol"}
        onClose={() => setSheet(null)}
        title={t.nftsFilterSymbol}
        options={facets.symbols}
        values={filters.symbol}
        onChange={(symbol) => onChange({ symbol })}
        loading={facetsLoading}
        emptyLabel={t.nftsFacetEmpty}
        maxHeight="68%"
      />

      <NftFilterSheet
        open={sheet === "filters"}
        onClose={() => setSheet(null)}
        title={t.nftsFilter}
        applyLabel={t.nftsApplyFilters}
        resetLabel={t.nftsResetFilters}
        emptyLabel={t.nftsFacetEmpty}
        loading={facetsLoading}
        maxHeight="85%"
        labels={{
          collection: t.nftsFilterCollection,
          model: t.nftsFilterModel,
          backdrop: t.nftsFilterBackdrop,
          symbol: t.nftsFilterSymbol,
        }}
        facets={facets}
        value={{
          collection: filters.collection,
          model: filters.model,
          backdrop: filters.backdrop,
          symbol: filters.symbol,
        }}
        onApply={(next) => onChange(next)}
      />
    </div>
  );
}

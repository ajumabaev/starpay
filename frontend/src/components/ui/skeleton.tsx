import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

/**
 * In-page data loading placeholders (API / cache miss).
 * Boot / auth / Telegram init must use SplashScreen — not these.
 */

/** Base shimmer bone — radius/size via className. */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("starpay-skeleton", className)} aria-hidden />;
}

function AmountFieldSkeleton() {
  return (
    <div className="rounded-[10px] bg-surface-hover p-4">
      <Skeleton className="mb-3 h-3 w-16 rounded-full" />
      <div className="flex items-end gap-3">
        <Skeleton className="h-9 flex-1 rounded-[8px]" />
        <Skeleton className="h-7 w-12 rounded-full" />
      </div>
      <div className="mt-3.5 h-4" />
    </div>
  );
}

/** Home buy form: two amount fields + swap + rate + wallet + CTA. */
export function BuyFormSkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-busy aria-label="Loading">
      <div className="relative flex flex-col gap-3">
        <AmountFieldSkeleton />
        <AmountFieldSkeleton />
        <div className="pointer-events-none absolute inset-x-0 top-1/2 z-10 flex -translate-y-1/2 justify-center">
          <Skeleton className="h-12 w-12 rounded-full border border-surface bg-background" />
        </div>
      </div>

      <div className="flex items-center justify-between gap-4">
        <Skeleton className="h-3.5 w-14 rounded-full" />
        <Skeleton className="h-3.5 w-36 rounded-full" />
      </div>

      <div className="mt-4">
        <Skeleton className="h-14 w-full rounded-full" />
        <div className="mt-3.5 h-4" />
      </div>

      <Skeleton className="h-[50px] w-full rounded-full" />
    </div>
  );
}

/** Orders list card matching OrderListItem. */
export function OrderListItemSkeleton() {
  return (
    <article className="rounded-[12px] bg-surface px-3 pt-3.5 pb-2" aria-hidden>
      <div className="flex items-center justify-between gap-2">
        <Skeleton className="h-4 w-24 rounded-full" />
        <div className="flex gap-1.5">
          <Skeleton className="h-8 w-16 rounded-full" />
          <Skeleton className="h-8 w-14 rounded-full" />
        </div>
      </div>
      <div className="mt-2.5 divide-y divide-border-subtle">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="flex items-center justify-between gap-3 py-2.5">
            <Skeleton className="h-3 w-20 rounded-full" />
            <Skeleton className="h-3 w-28 rounded-full" />
          </div>
        ))}
      </div>
    </article>
  );
}

export function OrdersListSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div className="grid grid-cols-1 gap-2 lg:grid-cols-2" aria-busy aria-label="Loading">
      {Array.from({ length: count }).map((_, i) => (
        <OrderListItemSkeleton key={i} />
      ))}
    </div>
  );
}

/** Pay page: amount + card + warning. */
export function PayPageSkeleton() {
  return (
    <div
      className="flex flex-col gap-8 lg:grid lg:grid-cols-[minmax(0,28rem)_minmax(0,1fr)] lg:items-center lg:gap-8"
      aria-busy
      aria-label="Loading"
    >
      <div className="contents lg:col-start-2 lg:row-start-1 lg:flex lg:flex-col lg:gap-6">
        <div className="order-1 flex flex-col items-center gap-2 lg:order-none lg:items-start">
          <Skeleton className="h-3 w-14 rounded-full" />
          <Skeleton className="h-10 w-48 rounded-full" />
        </div>
        <div className="order-3 rounded-[14px] bg-surface-hover px-3 py-5 lg:order-none">
          <Skeleton className="mx-auto h-4 w-52 rounded-full lg:mx-0" />
          <Skeleton className="mx-auto mt-2.5 h-3 w-64 rounded-full lg:mx-0" />
        </div>
      </div>

      <Skeleton className="order-2 aspect-[374/236] w-full rounded-[16px] lg:order-none lg:col-start-1 lg:row-start-1" />
    </div>
  );
}

/** Success page: icon + title + detail rows. */
export function SuccessPageSkeleton() {
  return (
    <div className="flex flex-col gap-6 pb-4" aria-busy aria-label="Loading">
      <div className="flex flex-col items-center gap-3">
        <Skeleton className="h-14 w-14 rounded-full" />
        <Skeleton className="h-6 w-40 rounded-full" />
      </div>

      <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="flex items-center justify-between gap-3 py-4">
            <Skeleton className="h-3 w-20 rounded-full" />
            <Skeleton className="h-3 w-28 rounded-full" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** @deprecated use page-specific skeletons */
export function SkeletonCard({ className }: { className?: string }) {
  return <Skeleton className={cn("h-28 w-full rounded-[12px]", className)} />;
}

/** @deprecated use page-specific skeletons */
export function SkeletonRow({ className }: { className?: string }) {
  return <Skeleton className={cn("h-16 w-full rounded-[12px]", className)} />;
}

export function SkeletonBlock({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={className} aria-busy aria-label="Loading">
      {children}
    </div>
  );
}

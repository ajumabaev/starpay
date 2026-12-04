import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

interface SectionToolbarProps {
  children: ReactNode;
  className?: string;
  innerClassName?: string;
}

/** Full-width section header bar; inner content respects max-width. */
export function SectionToolbar({ children, className, innerClassName }: SectionToolbarProps) {
  return (
    <div className={cn("relative z-30 w-full shrink-0 overflow-visible bg-toolbar", className)}>
      <div
        className={cn(
          "mx-auto flex w-full max-w-[var(--content-max-width)] px-[var(--space-page-x)]",
          "min-h-[var(--header-height)] items-center",
          innerClassName,
        )}
      >
        {children}
      </div>
    </div>
  );
}

interface PageContainerProps {
  children: ReactNode;
  className?: string;
  /** Stars / Premium buy forms — fixed 600px main column. */
  maxWidth?: "default" | "buy-form";
}

/** Centered page content with max-width and horizontal padding. */
export function PageContainer({ children, className, maxWidth = "default" }: PageContainerProps) {
  return (
    <div
      className={cn(
        "mx-auto w-full flex-1 px-[var(--space-page-x)] py-[var(--space-page-y)]",
        maxWidth === "default" && "max-w-[var(--content-max-width)]",
        maxWidth === "buy-form" && "max-w-[600px]",
        className,
      )}
    >
      {children}
    </div>
  );
}

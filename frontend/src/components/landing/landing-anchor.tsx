"use client";

import type { ReactNode } from "react";

import { scrollToLandingId } from "@/components/landing/landing-nav";

/**
 * In-page section link. A real `href="#id"` keeps the structure crawlable and works
 * without JS; the click handler adds the header-offset smooth scroll on top.
 */
export function LandingAnchor({
  targetId,
  className,
  onNavigate,
  children,
}: {
  targetId: string;
  className?: string;
  onNavigate?: () => void;
  children: ReactNode;
}) {
  return (
    <a
      href={`#${targetId}`}
      className={className}
      onClick={(event) => {
        event.preventDefault();
        onNavigate?.();
        scrollToLandingId(targetId);
      }}
    >
      {children}
    </a>
  );
}

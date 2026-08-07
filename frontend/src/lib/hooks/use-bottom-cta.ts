"use client";

import { useEffect, useSyncExternalStore } from "react";

import {
  clearBottomCta,
  getBottomCta,
  setBottomCta,
  subscribeBottomCta,
} from "@/lib/bottom-cta-store";

/** Read the currently registered bottom CTA (for MobileBottomNav). */
export function useBottomCtaState() {
  return useSyncExternalStore(subscribeBottomCta, getBottomCta, () => null);
}

/**
 * Register a page-owned CTA that replaces the default bottom nav while mounted.
 * When `enabled` is false the CTA is cleared (default nav shows).
 */
export function useBottomCta(opts: {
  enabled?: boolean;
  label: string;
  disabled?: boolean;
  loading?: boolean;
  onClick: () => void;
  secondary?: {
    ariaLabel: string;
    disabled?: boolean;
    onClick: () => void;
    icon: "copy";
  };
}) {
  const {
    enabled = true,
    label,
    disabled = false,
    loading = false,
    onClick,
    secondary,
  } = opts;

  useEffect(() => {
    if (!enabled) {
      clearBottomCta();
      return;
    }
    setBottomCta({ label, disabled, loading, onClick, secondary });
    return () => {
      clearBottomCta();
    };
  }, [enabled, label, disabled, loading, onClick, secondary]);
}

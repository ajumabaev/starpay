"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";

import {
  clearBottomCta,
  getBottomCta,
  setBottomCta,
  subscribeBottomCta,
  type BottomCtaSecondary,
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
  variant?: "primary" | "secondary";
  secondary?: BottomCtaSecondary;
  secondaryFirst?: boolean;
}) {
  const {
    enabled = true,
    label,
    disabled = false,
    loading = false,
    onClick,
    variant = "primary",
    secondary,
    secondaryFirst = false,
  } = opts;

  const onClickRef = useRef(onClick);
  onClickRef.current = onClick;

  useEffect(() => {
    if (!enabled) {
      clearBottomCta();
      return;
    }
    setBottomCta({
      label,
      disabled,
      loading,
      onClick: () => onClickRef.current(),
      variant,
      secondary,
      secondaryFirst,
    });
    return () => {
      clearBottomCta();
    };
  }, [enabled, label, disabled, loading, variant, secondary, secondaryFirst]);
}

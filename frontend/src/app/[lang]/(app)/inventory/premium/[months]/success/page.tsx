"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Legacy URL — premium activation returns to the premium list; outcome is in history / toasts. */
export default function InventoryPremiumWithdrawSuccessRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/inventory/premium");
  }, [router]);

  return null;
}
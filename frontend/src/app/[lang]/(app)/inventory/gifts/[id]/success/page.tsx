"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Legacy URL — gift withdraw returns to the gifts list; outcome is in history / toasts. */
export default function InventoryGiftWithdrawSuccessRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/inventory/gifts");
  }, [router]);

  return null;
}
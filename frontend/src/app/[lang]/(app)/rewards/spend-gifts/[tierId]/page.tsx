"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Spend-gift claim moved to inventory auto-grant + withdraw. */
export default function SpendGiftDetailRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/inventory/gifts");
  }, [router]);

  return null;
}

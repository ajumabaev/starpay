"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Legacy success URL — withdraw now returns to the form; outcome is toasted via SSE. */
export default function WithdrawSuccessRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/rewards/withdraw");
  }, [router]);

  return null;
}

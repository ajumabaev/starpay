"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

export default function ProfileCurrencyPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/profile/settings");
  }, [router]);

  return null;
}

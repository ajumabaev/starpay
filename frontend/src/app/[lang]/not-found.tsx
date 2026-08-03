"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Any locale-scoped 404 → home. */
export default function LangNotFound() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/");
  }, [router]);

  return null;
}

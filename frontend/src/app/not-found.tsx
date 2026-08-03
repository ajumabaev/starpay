"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Any Next.js 404 → home. */
export default function NotFoundPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/");
  }, [router]);

  return null;
}

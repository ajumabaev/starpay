"use client";

import { useEffect } from "react";

/** Inject <link rel="preload" as="image"> for LCP heroes — browser hits CDN directly. */
export function useImagePreload(
  enabled: boolean,
  src: string | undefined,
  srcSet?: string,
  sizes?: string,
) {
  useEffect(() => {
    if (!enabled || !src || typeof document === "undefined") return;

    const link = document.createElement("link");
    link.rel = "preload";
    link.as = "image";
    link.href = src;
    if (srcSet) link.setAttribute("imagesrcset", srcSet);
    if (sizes) link.setAttribute("imagesizes", sizes);
    link.setAttribute("fetchpriority", "high");
    document.head.appendChild(link);

    return () => {
      link.remove();
    };
  }, [enabled, src, srcSet, sizes]);
}

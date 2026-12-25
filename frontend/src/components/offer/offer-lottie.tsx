"use client";

import { useEffect, useState } from "react";

import { GiftLottiePlayer } from "@/components/gifts/gift-lottie-player";
import { cn } from "@/lib/cn";

const offerLottieCache = new Map<string, Promise<object>>();

function loadOfferLottie(src: string): Promise<object> {
  const cached = offerLottieCache.get(src);
  if (cached) return cached;

  const pending = fetch(src, { cache: "force-cache" })
    .then((response) => {
      if (!response.ok) throw new Error("offer lottie missing");
      return response.json() as Promise<object>;
    })
    .catch((error: unknown) => {
      offerLottieCache.delete(src);
      throw error;
    });

  offerLottieCache.set(src, pending);
  return pending;
}

export function OfferLottie({
  src,
  className,
}: {
  src: string;
  className?: string;
}) {
  const [animationData, setAnimationData] = useState<object | null>(null);

  useEffect(() => {
    let cancelled = false;
    void loadOfferLottie(src)
      .then((data) => {
        if (!cancelled) setAnimationData(data);
      })
      .catch(() => {
        if (!cancelled) setAnimationData(null);
      });
    return () => {
      cancelled = true;
    };
  }, [src]);

  return (
    <span className={cn("block", className)} aria-hidden>
      {animationData ? <GiftLottiePlayer animationData={animationData} /> : null}
    </span>
  );
}

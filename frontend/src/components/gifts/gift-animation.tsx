"use client";

import { useEffect, useState } from "react";

import { GiftLottiePlayer } from "@/components/gifts/gift-lottie-player";
import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl, getCachedLottieData } from "@/lib/gift-assets";

type Props = {
  previewUrl?: string | null;
  animatedUrl?: string | null;
  isAnimated?: boolean;
  className?: string;
};

function isWebmUrl(url: string | null): boolean {
  if (!url) return false;
  return url.split("?")[0].toLowerCase().endsWith(".webm");
}

function isTgsUrl(url: string | null): boolean {
  if (!url) return false;
  const path = url.split("?")[0].toLowerCase();
  return path.endsWith(".tgs") || path.includes("gift_animated");
}

/** Detail hero: TGS/WebM loop with raster preview underneath until ready. */
export function GiftAnimation({ previewUrl, animatedUrl, isAnimated, className }: Props) {
  const preview = ensureHttpsMediaUrl(previewUrl);
  const animated = ensureHttpsMediaUrl(animatedUrl);
  const [lottieData, setLottieData] = useState<object | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [overlayReady, setOverlayReady] = useState(false);

  const playTgs = Boolean(isAnimated && isTgsUrl(animated));
  const playWebm = Boolean(isAnimated && isWebmUrl(animated));
  const playRaster =
    Boolean(isAnimated && animated && !playTgs && !playWebm && !loadFailed);

  useEffect(() => {
    if (!playTgs || !animated) {
      setLottieData(null);
      setLoadFailed(false);
      return;
    }
    let cancelled = false;
    setLoadFailed(false);
    void getCachedLottieData(animated).then((json) => {
      if (cancelled) return;
      if (json) setLottieData(json);
      else setLoadFailed(true);
    });
    return () => {
      cancelled = true;
    };
  }, [animated, playTgs]);

  const showLottie = playTgs && Boolean(lottieData) && !loadFailed;
  const anyOverlay = Boolean(showLottie || playWebm || playRaster);

  useEffect(() => {
    if (!anyOverlay) setOverlayReady(false);
  }, [anyOverlay]);

  return (
    <div
      className={cn("relative mx-auto flex items-center justify-center", className)}
      style={{ width: 200, height: 200 }}
    >
      <div
        className="absolute inset-0 flex items-center justify-center transition-opacity"
        style={{ opacity: anyOverlay && overlayReady ? 0 : 1 }}
      >
        {preview ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={preview}
            alt=""
            width={200}
            height={200}
            decoding="async"
            className="h-[200px] w-[200px] object-contain"
          />
        ) : null}
      </div>

      {playWebm && animated ? (
        <video
          src={animated}
          className="absolute inset-0 m-auto h-[200px] w-[200px] object-contain"
          autoPlay
          loop
          muted
          playsInline
          onCanPlayThrough={() => setOverlayReady(true)}
          onLoadedData={() => setOverlayReady(true)}
          style={{ opacity: overlayReady ? 1 : 0 }}
        />
      ) : null}

      {playTgs ? (
        <div
          className="absolute inset-0 flex items-center justify-center"
          style={{ opacity: showLottie && overlayReady ? 1 : 0 }}
        >
          {lottieData ? (
            <GiftLottiePlayer
              animationData={lottieData}
              className="h-[200px] w-[200px]"
              onReady={() => setOverlayReady(true)}
            />
          ) : null}
        </div>
      ) : null}

      {playRaster && animated ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={animated}
          alt=""
          className="absolute inset-0 m-auto h-[200px] w-[200px] object-contain"
          decoding="async"
          onLoad={() => setOverlayReady(true)}
          style={{ opacity: overlayReady ? 1 : 0 }}
        />
      ) : null}
    </div>
  );
}

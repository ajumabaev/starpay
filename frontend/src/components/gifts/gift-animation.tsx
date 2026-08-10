"use client";

import { useEffect, useState } from "react";

import { GiftLottiePlayer } from "@/components/gifts/gift-lottie-player";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { cn } from "@/lib/cn";
import {
  ensureHttpsMediaUrl,
  getCachedLottieData,
  peekCachedLottieData,
} from "@/lib/gift-assets";
import { isMediaUrlReady } from "@/lib/media-ready";

type Props = {
  previewUrl?: string | null;
  /** Same-origin fallback if CDN preview fails (Telegram WebView). */
  fallbackPreviewUrl?: string | null;
  animatedUrl?: string | null;
  fallbackAnimatedUrl?: string | null;
  isAnimated?: boolean;
  className?: string;
  /** CSS px box size when not filling parent. */
  size?: number;
  /** Soft radial dissolve at edges (NFT heroes). */
  edgeFade?: boolean;
  /** Hide bitmap until parent allows (e.g. wait for hero bg). */
  reveal?: boolean;
  variant?: "nft" | "gift";
  onPreviewReady?: () => void;
  onPreviewError?: () => void;
};

function isWebmUrl(url: string | null): boolean {
  if (!url) return false;
  return url.split("?")[0].toLowerCase().endsWith(".webm");
}

/** TGS (gzip), Fragment Lottie JSON, or same-origin gift/nft media proxy. */
function isLottieUrl(url: string | null): boolean {
  if (!url) return false;
  const path = url.split("?")[0].toLowerCase();
  return (
    path.endsWith(".tgs") ||
    path.endsWith(".lottie.json") ||
    path.endsWith("/lottie") ||
    path.endsWith("/animated") ||
    path.includes("gift_animated") ||
    path.includes(".lottie.")
  );
}

const EDGE_FADE_MASK =
  // Soft vignette: keep the subject solid, dissolve the outer card into hero bg.
  "radial-gradient(ellipse 92% 92% at 50% 46%, #000 34%, rgba(0,0,0,0.88) 52%, rgba(0,0,0,0.35) 68%, transparent 82%)";

/** Detail/list hero: TGS/WebM/Lottie loop with raster preview underneath until ready. */
export function GiftAnimation({
  previewUrl,
  fallbackPreviewUrl,
  animatedUrl,
  fallbackAnimatedUrl,
  isAnimated,
  className,
  size = 200,
  edgeFade = false,
  reveal = true,
  variant = "gift",
  onPreviewReady,
  onPreviewError,
}: Props) {
  const preview = ensureHttpsMediaUrl(previewUrl);
  const previewFallback = ensureHttpsMediaUrl(fallbackPreviewUrl);
  const animatedPrimary = ensureHttpsMediaUrl(animatedUrl);
  const animatedFallback = ensureHttpsMediaUrl(fallbackAnimatedUrl);
  const cachedLottie = peekCachedLottieData(animatedPrimary);
  const [animated, setAnimated] = useState<string | null>(animatedPrimary);
  const [lottieData, setLottieData] = useState<object | null>(() => cachedLottie);
  const [loadFailed, setLoadFailed] = useState(false);
  const [overlayReady, setOverlayReady] = useState(() => Boolean(cachedLottie));
  const [previewReady, setPreviewReady] = useState(() =>
    Boolean(
      (preview && isMediaUrlReady(preview)) ||
        (previewFallback && isMediaUrlReady(previewFallback)),
    ),
  );
  const box = Math.max(64, Math.round(size));
  const boxStyle = { width: box, height: box };

  useEffect(() => {
    setAnimated(animatedPrimary);
    const peek = peekCachedLottieData(animatedPrimary);
    setLottieData(peek);
    setLoadFailed(false);
    setOverlayReady(Boolean(peek));
  }, [animatedPrimary]);

  const playTgs = Boolean(isAnimated && animated && isLottieUrl(animated));
  const playWebm = Boolean(isAnimated && animated && isWebmUrl(animated));
  const playRaster =
    Boolean(isAnimated && animated && !playTgs && !playWebm && !loadFailed);

  useEffect(() => {
    if (
      (preview && isMediaUrlReady(preview)) ||
      (previewFallback && isMediaUrlReady(previewFallback))
    ) {
      setPreviewReady(true);
      return;
    }
    setPreviewReady(false);
  }, [preview, previewFallback]);

  // Start Lottie fetch immediately (parallel with preview); only gate *display* on previewReady.
  useEffect(() => {
    if (!playTgs || !animated) {
      if (!playTgs) {
        setLottieData(null);
        setLoadFailed(false);
      }
      return;
    }
    const peek = peekCachedLottieData(animated);
    if (peek) {
      setLottieData(peek);
      setOverlayReady(true);
      setLoadFailed(false);
      return;
    }
    let cancelled = false;
    setLoadFailed(false);
    void getCachedLottieData(animated).then((json) => {
      if (cancelled) return;
      if (json) {
        setLottieData(json);
        return;
      }
      if (
        animatedFallback &&
        animated === animatedPrimary &&
        animatedFallback !== animatedPrimary
      ) {
        setAnimated(animatedFallback);
        return;
      }
      setLoadFailed(true);
    });
    return () => {
      cancelled = true;
    };
  }, [animated, animatedFallback, animatedPrimary, playTgs]);

  const showLottie = playTgs && Boolean(lottieData) && !loadFailed;
  const anyOverlay = Boolean(showLottie || playWebm || playRaster);
  // NFT JPEG already includes the backdrop — keep it under Lottie (Telegram-style).
  // Gifts: hide static preview once the animation layer is ready.
  const hidePreviewWhenReady = variant !== "nft" && anyOverlay && overlayReady;

  useEffect(() => {
    if (!anyOverlay) {
      setOverlayReady(false);
      return;
    }
    if (lottieData) setOverlayReady(true);
  }, [anyOverlay, lottieData]);

  const handlePreviewReady = () => {
    setPreviewReady(true);
    onPreviewReady?.();
  };

  // Shared layer box — preview / lottie / video must share identical geometry
  // so the first paint and the animation never jump size.
  const layerClass = "absolute inset-0 flex items-center justify-center overflow-hidden";

  return (
    <div
      className={cn("relative mx-auto flex items-center justify-center", className)}
      style={{
        ...boxStyle,
        ...(edgeFade
          ? { maskImage: EDGE_FADE_MASK, WebkitMaskImage: EDGE_FADE_MASK }
          : null),
      }}
    >
      <div
        className={layerClass}
        style={{ opacity: hidePreviewWhenReady ? 0 : 1 }}
      >
        <CatalogMediaImage
          src={preview}
          fallbackSrc={previewFallback}
          variant={variant}
          fit="contain"
          priority
          loading="eager"
          reveal={reveal}
          surface={false}
          className="h-full w-full"
          imgClassName="h-full w-full"
          onLoad={handlePreviewReady}
          onError={() => {
            setPreviewReady(false);
            onPreviewError?.();
          }}
        />
      </div>

      {playWebm && animated && previewReady ? (
        <div
          className={layerClass}
          style={{ opacity: overlayReady && reveal ? 1 : 0 }}
        >
          <video
            src={animated}
            className="h-full w-full object-contain"
            autoPlay
            loop
            muted
            playsInline
            onCanPlayThrough={() => setOverlayReady(true)}
            onLoadedData={() => setOverlayReady(true)}
          />
        </div>
      ) : null}

      {playTgs && previewReady ? (
        <div
          className={layerClass}
          style={{ opacity: showLottie && overlayReady && reveal ? 1 : 0 }}
        >
          {lottieData ? (
            <GiftLottiePlayer
              animationData={lottieData}
              className="h-full w-full"
              onReady={() => setOverlayReady(true)}
            />
          ) : null}
        </div>
      ) : null}

      {playRaster && animated && previewReady ? (
        <div
          className={layerClass}
          style={{ opacity: overlayReady && reveal ? 1 : 0 }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={animated}
            alt=""
            width={box}
            height={box}
            decoding="async"
            draggable={false}
            className="h-full w-full object-contain"
            onLoad={() => setOverlayReady(true)}
          />
        </div>
      ) : null}
    </div>
  );
}

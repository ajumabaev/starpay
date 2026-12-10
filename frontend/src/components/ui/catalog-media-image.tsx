"use client";

import { Cube, Gift } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { isMediaUrlReady, markMediaUrlReady } from "@/lib/media-ready";

type Variant = "nft" | "gift";

type Props = {
  src?: string | null;
  /** Tried automatically if primary `src` fails (e.g. CDN → same-origin proxy). */
  fallbackSrc?: string | null;
  /** Width-descriptor candidates for `src` (browser picks by device size / DPR). Dropped once `fallbackSrc` is used. */
  srcSet?: string;
  sizes?: string;
  alt?: string;
  className?: string;
  imgClassName?: string;
  fit?: "cover" | "contain";
  variant?: Variant;
  priority?: boolean;
  loading?: "lazy" | "eager";
  onLoad?: () => void;
  onError?: () => void;
  /** Fade bitmap in on first load; when false, show at full opacity as soon as ready. */
  reveal?: boolean;
  fallback?: ReactNode;
  /** When false, no gray plate under the bitmap (NFT/gift heroes). Default true for list cards. */
  surface?: boolean;
};

/** URLs that already painted successfully this session — skip fade on remount. */
export { isMediaUrlReady, markMediaUrlReady } from "@/lib/media-ready";

function DefaultFallback({ variant }: { variant: Variant }) {
  if (variant === "gift") {
    return <Gift size={40} weight="fill" className="text-muted-foreground" aria-hidden />;
  }
  return <Cube size={40} weight="duotone" className="text-muted-foreground" aria-hidden />;
}

/**
 * Gray surface while loading / failed; fades the bitmap in on first load only.
 * For NFT: prefer same-origin proxy `src` (Telegram blocks Fragment CDN).
 */
export function CatalogMediaImage({
  src,
  fallbackSrc,
  srcSet,
  sizes,
  alt = "",
  className,
  imgClassName,
  fit = "cover",
  variant = "nft",
  priority = false,
  loading,
  onLoad,
  onError,
  reveal = true,
  fallback,
  surface = true,
}: Props) {
  const primary = ensureHttpsMediaUrl(src);
  const secondary = ensureHttpsMediaUrl(fallbackSrc);
  const initial = primary || secondary;
  const [active, setActive] = useState<string | null>(initial);
  const imgRef = useRef<HTMLImageElement>(null);
  const notifiedRef = useRef(false);
  const onLoadRef = useRef(onLoad);
  const onErrorRef = useRef(onError);
  onLoadRef.current = onLoad;
  onErrorRef.current = onError;

  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">(() => {
    if (!initial) return "error";
    return isMediaUrlReady(initial) ? "ready" : "loading";
  });
  const [skipFade, setSkipFade] = useState(() => Boolean(initial && isMediaUrlReady(initial)));

  useEffect(() => {
    notifiedRef.current = false;
    const next = primary || secondary;
    setActive(next);
    if (!next) {
      setStatus("error");
      setSkipFade(false);
      return;
    }
    if (isMediaUrlReady(next)) {
      setStatus("ready");
      setSkipFade(true);
      if (!notifiedRef.current) {
        notifiedRef.current = true;
        onLoadRef.current?.();
      }
      return;
    }
    setSkipFade(false);
    setStatus("loading");
  }, [primary, secondary]);

  const markReady = () => {
    markMediaUrlReady(active);
    setStatus("ready");
    if (!notifiedRef.current) {
      notifiedRef.current = true;
      onLoadRef.current?.();
    }
  };

  const markError = () => {
    if (active && secondary && active === primary && secondary !== primary) {
      notifiedRef.current = false;
      setActive(secondary);
      if (isMediaUrlReady(secondary)) {
        setStatus("ready");
        setSkipFade(true);
        if (!notifiedRef.current) {
          notifiedRef.current = true;
          onLoadRef.current?.();
        }
      } else {
        setSkipFade(false);
        setStatus("loading");
      }
      return;
    }
    setStatus("error");
    if (!notifiedRef.current) {
      notifiedRef.current = true;
      onErrorRef.current?.();
    }
  };

  useEffect(() => {
    if (!active) return;
    const id = window.requestAnimationFrame(() => {
      const img = imgRef.current;
      if (!img) return;
      if (img.complete) {
        if (img.naturalWidth > 0) {
          markReady();
          setSkipFade(true);
        } else {
          markError();
        }
      }
    });
    return () => window.cancelAnimationFrame(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const showImg = Boolean(active) && status !== "error";
  const isReady = showImg && status === "ready";

  return (
    <div
      className={cn(
        "relative overflow-hidden",
        surface && "bg-surface",
        className,
      )}
    >
      {showImg ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          ref={imgRef}
          src={active!}
          srcSet={active === primary ? srcSet : undefined}
          sizes={active === primary && srcSet ? sizes : undefined}
          alt={alt}
          decoding="async"
          loading={loading ?? (priority ? "eager" : "lazy")}
          fetchPriority={priority ? "high" : "auto"}
          draggable={false}
          className={cn(
            "h-full w-full",
            reveal && !skipFade && "transition-opacity duration-200",
            fit === "cover" ? "object-cover" : "object-contain",
            isReady ? "opacity-100" : "opacity-0",
            imgClassName,
          )}
          onLoad={markReady}
          onError={markError}
        />
      ) : null}

      {!isReady ? (
        <div
          className={cn(
            "pointer-events-none absolute inset-0 flex items-center justify-center",
            (status === "error" || !active) && surface && "bg-surface",
          )}
        >
          {status === "error" || !active ? fallback ?? <DefaultFallback variant={variant} /> : null}
        </div>
      ) : null}
    </div>
  );
}

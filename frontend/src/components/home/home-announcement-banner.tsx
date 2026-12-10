"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { useImagePreload } from "@/lib/hooks/use-image-preload";
import { useShopAnnouncements } from "@/lib/hooks/use-shop-announcements";
import type { ShopAnnouncementItem } from "@/lib/shop-announcements";
import { warmImageUrl } from "@/lib/warm-media";

/** Shop announcement creative, 1200×322 — mobile shop only. */
const ANNOUNCEMENT_SIZES = "calc((100vw - 24px) * 0.95)";
const ASPECT_CLASS = "aspect-[1200/322]";
/** Narrower than the shop column; active slide stays centered. */
const ANNOUNCEMENT_CARD_WIDTH_RATIO = 0.95;
/** Space between announcement cards in the carousel (matches `gap-2`). */
const ANNOUNCEMENT_SLIDE_GAP_PX = 8;

const SWIPE_PX = 48;
const SWIPE_VELOCITY = 0.4;
const AUTO_ADVANCE_MS = 5_000;
const AUTO_FREEZE_AFTER_INTERACTION_MS = 12_000;

function extendAutoFreeze(ref: React.RefObject<number>) {
  ref.current = Date.now() + AUTO_FREEZE_AFTER_INTERACTION_MS;
}

function tileIndexForSlide(slideIndex: number, count: number, looped: boolean): number {
  if (!looped || count <= 0) return slideIndex;
  if (slideIndex <= 0) return count - 1;
  if (slideIndex >= count + 1) return 0;
  return slideIndex - 1;
}

function warmNeighborAnnouncementImages(
  tiles: ShopAnnouncementItem[],
  position: number,
  looped: boolean,
) {
  const count = tiles.length;
  if (!count) return;
  for (const slideIndex of [position - 1, position, position + 1]) {
    const tile = tiles[tileIndexForSlide(slideIndex, count, looped)];
    if (tile?.image_url) warmImageUrl(tile.image_url);
  }
}

export function HomeAnnouncementBanner() {
  const { slides, visible, loading } = useShopAnnouncements();
  const tiles = slides;

  if (!visible && !loading) return null;
  if (!visible) return null;

  return <HomeAnnouncementCarousel tiles={tiles} />;
}

function HomeAnnouncementCarousel({ tiles }: { tiles: ShopAnnouncementItem[] }) {
  const count = tiles.length;
  const looped = count > 1;

  const slides = useMemo(() => {
    if (!looped) return tiles;
    return [tiles[count - 1]!, ...tiles, tiles[0]!];
  }, [count, looped, tiles]);

  const [position, setPosition] = useState(looped ? 1 : 0);
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [motionEnabled, setMotionEnabled] = useState(true);
  const [width, setWidth] = useState(0);
  const viewportRef = useRef<HTMLDivElement>(null);
  const startXRef = useRef(0);
  const startYRef = useRef(0);
  const startTsRef = useRef(0);
  const dragXRef = useRef(0);
  const axisRef = useRef<"x" | "y" | null>(null);
  const positionRef = useRef(looped ? 1 : 0);
  const freezeAutoUntilRef = useRef(0);
  const snappingRef = useRef(false);
  const transitioningRef = useRef(false);
  const slidesKey = useMemo(() => tiles.map((s) => s.id).join("\0"), [tiles]);

  positionRef.current = position;

  useEffect(() => {
    const start = looped ? 1 : 0;
    setPosition(start);
    positionRef.current = start;
    setDragX(0);
    dragXRef.current = 0;
    setDragging(false);
    setMotionEnabled(true);
    snappingRef.current = false;
    transitioningRef.current = false;
  }, [looped, slidesKey]);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const sync = () => setWidth(el.clientWidth || window.innerWidth);
    sync();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(sync) : null;
    ro?.observe(el);
    window.addEventListener("resize", sync);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", sync);
    };
  }, []);

  const snapCloneIfNeeded = useCallback(
    (pos: number) => {
      if (!looped || snappingRef.current) return;
      if (pos !== 0 && pos !== count + 1) return;
      snappingRef.current = true;
      transitioningRef.current = false;
      setMotionEnabled(false);
      setPosition(pos === 0 ? count : 1);
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          setMotionEnabled(true);
          snappingRef.current = false;
        });
      });
    },
    [count, looped],
  );

  const goTo = useCallback(
    (next: number, fromUser = false) => {
      if (count <= 0) return;
      if (fromUser) {
        freezeAutoUntilRef.current = Date.now() + AUTO_FREEZE_AFTER_INTERACTION_MS;
      }
      const clamped = looped
        ? Math.max(0, Math.min(next, count + 1))
        : Math.max(0, Math.min(next, count - 1));
      setMotionEnabled(true);
      transitioningRef.current = true;
      setPosition(clamped);
      setDragX(0);
      dragXRef.current = 0;
    },
    [count, looped],
  );

  useEffect(() => {
    if (count <= 1) return;
    const timer = window.setInterval(() => {
      if (Date.now() < freezeAutoUntilRef.current) return;
      if (transitioningRef.current || snappingRef.current) return;
      const pos = positionRef.current;
      if (looped && (pos === 0 || pos >= count + 1)) {
        snapCloneIfNeeded(pos);
        return;
      }
      goTo(pos + 1);
    }, AUTO_ADVANCE_MS);
    return () => window.clearInterval(timer);
  }, [count, goTo, looped, snapCloneIfNeeded]);

  const onTrackTransitionEnd = useCallback(
    (event: React.TransitionEvent<HTMLDivElement>) => {
      if (event.target !== event.currentTarget) return;
      if (event.propertyName !== "transform") return;
      if (dragging) return;
      transitioningRef.current = false;
      snapCloneIfNeeded(positionRef.current);
    },
    [dragging, snapCloneIfNeeded],
  );

  useEffect(() => {
    if (!looped || dragging || count <= 1) return;
    if (position !== 0 && position !== count + 1) return;
    const timer = window.setTimeout(() => {
      if (!dragging) snapCloneIfNeeded(positionRef.current);
    }, 360);
    return () => window.clearTimeout(timer);
  }, [count, dragging, looped, position, snapCloneIfNeeded]);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el || count <= 1) return;

    const onStart = (event: TouchEvent) => {
      if (event.touches.length !== 1) return;
      extendAutoFreeze(freezeAutoUntilRef);
      const touch = event.touches[0]!;
      startXRef.current = touch.clientX;
      startYRef.current = touch.clientY;
      startTsRef.current = performance.now();
      dragXRef.current = 0;
      axisRef.current = null;
      setDragging(true);
      setDragX(0);
    };

    const onMove = (event: TouchEvent) => {
      if (axisRef.current === "y") return;
      const touch = event.touches[0];
      if (!touch) return;
      const dx = touch.clientX - startXRef.current;
      const dy = touch.clientY - startYRef.current;
      if (axisRef.current == null) {
        if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
        axisRef.current = Math.abs(dx) >= Math.abs(dy) ? "x" : "y";
        if (axisRef.current === "y") {
          setDragging(false);
          setDragX(0);
          dragXRef.current = 0;
          return;
        }
        extendAutoFreeze(freezeAutoUntilRef);
      }
      event.preventDefault();
      dragXRef.current = dx;
      setDragX(dx);
    };

    const onEnd = () => {
      if (axisRef.current !== "x") {
        setDragging(false);
        axisRef.current = null;
        return;
      }
      const dx = dragXRef.current;
      const elapsed = Math.max(16, performance.now() - startTsRef.current);
      const velocity = Math.abs(dx) / elapsed;
      setDragging(false);
      axisRef.current = null;
      if (Math.abs(dx) >= SWIPE_PX || velocity >= SWIPE_VELOCITY) {
        goTo(positionRef.current + (dx < 0 ? 1 : -1), true);
        return;
      }
      setDragX(0);
      dragXRef.current = 0;
    };

    el.addEventListener("touchstart", onStart, { passive: true });
    el.addEventListener("touchmove", onMove, { passive: false });
    el.addEventListener("touchend", onEnd);
    el.addEventListener("touchcancel", onEnd);
    return () => {
      el.removeEventListener("touchstart", onStart);
      el.removeEventListener("touchmove", onMove);
      el.removeEventListener("touchend", onEnd);
      el.removeEventListener("touchcancel", onEnd);
    };
  }, [count, goTo]);

  useEffect(() => {
    if (!tiles.length) return;
    warmNeighborAnnouncementImages(tiles, position, looped);
  }, [looped, position, tiles]);

  const viewportW = width || 390;
  const spaced = count > 1;
  const cardColumnW = Math.max(0, viewportW - (spaced ? ANNOUNCEMENT_SLIDE_GAP_PX : 0));
  const cardW = Math.max(0, Math.round(cardColumnW * ANNOUNCEMENT_CARD_WIDTH_RATIO));
  const stride = spaced ? cardW + ANNOUNCEMENT_SLIDE_GAP_PX : cardW;
  const trackW = slides.length * cardW + Math.max(0, slides.length - 1) * (spaced ? ANNOUNCEMENT_SLIDE_GAP_PX : 0);
  const centerBias = viewportW / 2 - cardW / 2;
  const offset = centerBias - position * stride + dragX;
  const imageSizes = cardW > 0 ? `${Math.round(cardW)}px` : ANNOUNCEMENT_SIZES;
  const heroSrc = ensureHttpsMediaUrl(tiles[0]?.image_url);
  useImagePreload(count > 0 && Boolean(heroSrc), heroSrc ?? undefined, undefined, imageSizes);

  if (count === 0) return null;

  return (
    <div className="lg:hidden" data-onboard="home-announcement">
      <div
        ref={viewportRef}
        className="relative w-full touch-pan-y"
        role="region"
        aria-roledescription="carousel"
        aria-label="Объявления"
      >
        <div
          className={cn(
            "flex",
            spaced && "gap-2",
            dragging || !motionEnabled
              ? "transition-none"
              : "transition-transform duration-300 ease-out",
          )}
          style={{
            width: trackW,
            transform: `translate3d(${offset}px, 0, 0)`,
          }}
          onTransitionEnd={onTrackTransitionEnd}
        >
          {slides.map((slide, i) => {
            const nearViewport = Math.abs(i - position) <= 1;
            return (
              <AnnouncementSlideLink
                key={`${slide.id}-${i}`}
                slide={slide}
                width={cardW}
                imageSizes={imageSizes}
                priority={i === position}
                loading={nearViewport ? "eager" : "lazy"}
                dragXRef={dragXRef}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}

function AnnouncementSlideLink({
  slide,
  width,
  imageSizes,
  priority,
  loading,
  dragXRef,
}: {
  slide: ShopAnnouncementItem;
  width: number;
  imageSizes: string;
  priority: boolean;
  loading: "eager" | "lazy";
  dragXRef: React.RefObject<number>;
}) {
  return (
    <div className="shrink-0" style={{ width }}>
      <a
        href={slide.href}
        target="_blank"
        rel="noopener noreferrer"
        className={cn(
          "block overflow-hidden rounded-[14px] bg-surface-elevated",
          "transition-opacity duration-200 ease-out active:opacity-90",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
        onClick={(e) => {
          if (Math.abs(dragXRef.current) > 8) {
            e.preventDefault();
          }
        }}
      >
        <span className={cn("relative block w-full", ASPECT_CLASS)}>
          <CatalogMediaImage
            src={slide.image_url}
            alt=""
            fit="cover"
            className={cn("absolute inset-0 h-full w-full", ASPECT_CLASS)}
            imgClassName="h-full w-full object-cover"
            sizes={imageSizes}
            priority={priority}
            loading={loading}
            surface={false}
            reveal={false}
          />
        </span>
      </a>
    </div>
  );
}
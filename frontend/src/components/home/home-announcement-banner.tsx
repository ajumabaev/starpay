"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { useImagePreload } from "@/lib/hooks/use-image-preload";
import { useAppMobileViewport } from "@/lib/hooks/use-app-mobile-viewport";
import {
  useShopAnnouncements,
  type ShopAnnouncementSlide,
} from "@/lib/hooks/use-shop-announcements";
import { localizePath } from "@/lib/i18n/locale";
import { shopAnnouncementWarmUrls } from "@/lib/shop-announcements";
import { warmImageUrls } from "@/lib/warm-media";

/** Shop announcement creative, 1200×322 — mobile shop only; bleeds to device edges. */
const ANNOUNCEMENT_IMAGE_SIZES = "100vw";
const ASPECT_CLASS = "aspect-[1200/322]";
/** Space between announcement cards in the carousel (matches `gap-2`). */
const ANNOUNCEMENT_SLIDE_GAP_PX = 8;
/** Card width vs content area when 2+ slides (active centered, neighbors peek). */
const ANNOUNCEMENT_MULTI_CARD_WIDTH_RATIO = 0.94;

const SWIPE_PX = 48;
const SWIPE_VELOCITY = 0.4;
const AUTO_ADVANCE_MS = 5_000;
const AUTO_FREEZE_AFTER_INTERACTION_MS = 12_000;
const CAROUSEL_SESSION_KEY = "starpay:shop-announcement-carousel";

type CarouselSession = {
  slideId: string;
  freezeAutoUntil: number;
};

function readCarouselSession(): CarouselSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(CAROUSEL_SESSION_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw) as Partial<CarouselSession>;
    const slideId = typeof data.slideId === "string" ? data.slideId.trim() : "";
    if (!slideId) return null;
    const freezeAutoUntil =
      typeof data.freezeAutoUntil === "number" && Number.isFinite(data.freezeAutoUntil)
        ? data.freezeAutoUntil
        : 0;
    return { slideId, freezeAutoUntil };
  } catch {
    return null;
  }
}

function writeCarouselSession(slideId: string, freezeAutoUntil: number) {
  if (typeof window === "undefined") return;
  const id = slideId.trim();
  if (!id) return;
  try {
    sessionStorage.setItem(
      CAROUSEL_SESSION_KEY,
      JSON.stringify({ slideId: id, freezeAutoUntil } satisfies CarouselSession),
    );
  } catch {
    /* quota / private mode */
  }
}

function realIndexFromSession(tiles: ShopAnnouncementSlide[]): number {
  const saved = readCarouselSession();
  if (!saved) return 0;
  const idx = tiles.findIndex((t) => t.id === saved.slideId);
  return idx >= 0 ? idx : 0;
}

function loopedPosition(realIndex: number, count: number, looped: boolean): number {
  if (count <= 0) return 0;
  const clamped = Math.min(Math.max(0, realIndex), count - 1);
  return looped ? clamped + 1 : clamped;
}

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
  tiles: ShopAnnouncementSlide[],
  position: number,
  looped: boolean,
) {
  const count = tiles.length;
  if (!count) return;
  for (const slideIndex of [position - 1, position, position + 1]) {
    const tile = tiles[tileIndexForSlide(slideIndex, count, looped)];
    if (tile) warmImageUrls(shopAnnouncementWarmUrls(tile), 2);
  }
}

export function HomeAnnouncementBanner() {
  const isMobileViewport = useAppMobileViewport();
  const { slides, visible, hasMore, loadMore, loadingMore } = useShopAnnouncements({
    enabled: isMobileViewport,
  });

  if (!isMobileViewport || !visible) return null;

  return (
    <div className="-mx-[var(--space-page-x)] min-h-0 w-[calc(100%+2*var(--space-page-x))] max-w-[100vw]">
      <HomeAnnouncementCarousel
        tiles={slides}
        hasMore={hasMore}
        loadMore={loadMore}
        loadingMore={loadingMore}
      />
    </div>
  );
}

function HomeAnnouncementCarousel({
  tiles,
  hasMore,
  loadMore,
  loadingMore,
}: {
  tiles: ShopAnnouncementSlide[];
  hasMore: boolean;
  loadMore: () => void | Promise<void>;
  loadingMore: boolean;
}) {
  const count = tiles.length;
  const looped = count > 1;

  const slides = useMemo(() => {
    if (!looped) return tiles;
    return [tiles[count - 1]!, ...tiles, tiles[0]!];
  }, [count, looped, tiles]);

  const [position, setPosition] = useState(() => {
    const real = realIndexFromSession(tiles);
    return loopedPosition(real, tiles.length, tiles.length > 1);
  });
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [motionEnabled, setMotionEnabled] = useState(true);
  const [width, setWidth] = useState(0);
  const [pagePadX, setPagePadX] = useState(12);
  const viewportRef = useRef<HTMLDivElement>(null);
  const startXRef = useRef(0);
  const startYRef = useRef(0);
  const startTsRef = useRef(0);
  const dragXRef = useRef(0);
  const axisRef = useRef<"x" | "y" | null>(null);
  const positionRef = useRef(0);
  const freezeAutoUntilRef = useRef(0);
  const snappingRef = useRef(false);
  const transitioningRef = useRef(false);
  const slidesKey = useMemo(() => tiles.map((s) => s.id).join("\0"), [tiles]);
  const layoutReady = width > 0;

  positionRef.current = position;

  useLayoutEffect(() => {
    const saved = readCarouselSession();
    if (saved?.freezeAutoUntil) {
      freezeAutoUntilRef.current = Math.max(freezeAutoUntilRef.current, saved.freezeAutoUntil);
    }
  }, []);

  useEffect(() => {
    if (count <= 0) return;
    if (looped && (position === 0 || position === count + 1)) return;
    const realIndex = tileIndexForSlide(position, count, looped);
    const slide = tiles[realIndex];
    if (slide) writeCarouselSession(slide.id, freezeAutoUntilRef.current);
  }, [count, looped, position, tiles]);

  const measureViewport = useCallback(() => {
    const el = viewportRef.current;
    if (!el) return;
    const next = el.clientWidth;
    if (next > 0) setWidth(next);
    const raw = getComputedStyle(document.documentElement).getPropertyValue("--space-page-x").trim();
    const pad = parseFloat(raw);
    if (Number.isFinite(pad) && pad >= 0) setPagePadX(pad);
  }, []);

  useLayoutEffect(() => {
    measureViewport();
  }, [measureViewport, slidesKey, count]);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const sync = () => {
      const next = el.clientWidth;
      if (next > 0) setWidth(next);
    };
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(sync) : null;
    ro?.observe(el);
    window.addEventListener("resize", sync);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", sync);
    };
  }, [slidesKey, count]);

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

  useEffect(() => {
    if (!hasMore || loadingMore || count <= 0) return;
    const realIndex = tileIndexForSlide(position, count, looped);
    if (realIndex >= count - 2) void loadMore();
  }, [count, hasMore, loadMore, loadingMore, looped, position, tiles.length]);

  const viewportW = width > 0 ? width : typeof window !== "undefined" ? window.innerWidth : 390;
  const spaced = count > 1;
  const contentW = Math.max(0, viewportW - 2 * pagePadX);
  const cardW = Math.max(
    0,
    Math.round(spaced ? contentW * ANNOUNCEMENT_MULTI_CARD_WIDTH_RATIO : contentW),
  );
  const stride = spaced ? cardW + ANNOUNCEMENT_SLIDE_GAP_PX : cardW;
  const trackW = slides.length * cardW + Math.max(0, slides.length - 1) * (spaced ? ANNOUNCEMENT_SLIDE_GAP_PX : 0);
  const centerBias = spaced ? viewportW / 2 - cardW / 2 - pagePadX : 0;
  const offset = centerBias - position * stride + dragX;
  const imageSizes =
    cardW > 0 ? `${Math.round(cardW)}px` : ANNOUNCEMENT_IMAGE_SIZES;
  const heroSrc = ensureHttpsMediaUrl(tiles[0]?.display_image_url);
  useImagePreload(count > 0 && Boolean(heroSrc), heroSrc ?? undefined, undefined, imageSizes);

  if (count === 0) return null;

  return (
    <div data-onboard="home-announcement">
      <div
        ref={viewportRef}
        className="relative w-full min-w-0 overflow-x-hidden touch-pan-y"
        role="region"
        aria-roledescription="carousel"
        aria-label="Объявления"
      >
        <div
          className={cn(
            "flex px-[var(--space-page-x)]",
            spaced && "gap-2",
            dragging || !motionEnabled || !layoutReady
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
                rounded={spaced}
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
  rounded,
}: {
  slide: ShopAnnouncementSlide;
  width: number;
  imageSizes: string;
  priority: boolean;
  loading: "eager" | "lazy";
  dragXRef: React.RefObject<number>;
  rounded: boolean;
}) {
  const router = useRouter();
  const { locale } = useAuth();
  const isInternal = slide.href_type === "internal";
  const externalHref = isInternal ? undefined : slide.href;
  const internalPath = isInternal ? localizePath(slide.href, locale) : undefined;

  return (
    <div className="shrink-0" style={{ width }}>
      <a
        href={isInternal ? internalPath : externalHref}
        target={isInternal ? undefined : "_blank"}
        rel={isInternal ? undefined : "noopener noreferrer"}
        className={cn(
          "block overflow-hidden bg-surface-elevated",
          rounded ? "rounded-[14px]" : "rounded-none",
          "transition-opacity duration-200 ease-out active:opacity-90",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
        onClick={(e) => {
          if (Math.abs(dragXRef.current) > 8) {
            e.preventDefault();
            return;
          }
          if (!isInternal) {
            const tg = typeof window !== "undefined" ? window.Telegram?.WebApp : undefined;
            if (tg?.openLink && externalHref) {
              e.preventDefault();
              tg.openLink(externalHref);
            }
            return;
          }
          e.preventDefault();
          if (internalPath) router.push(internalPath);
        }}
      >
        <span className={cn("relative block w-full", ASPECT_CLASS)}>
          <CatalogMediaImage
            src={slide.display_image_url}
            fallbackSrc={slide.display_image_fallback}
            srcSet={slide.display_image_srcset}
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
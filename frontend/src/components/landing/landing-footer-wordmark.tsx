"use client";

import { useLayoutEffect, useRef } from "react";

import { landingContainerClass } from "@/components/landing/landing-layout";
import { scrollToLandingTop } from "@/components/landing/landing-nav";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";

const LABEL = "STARPAY";
const FIT_BASE_PX = 100;

/** Single-line wordmark; font-size scales to the track width (within landing max-width). */
export function LandingFooterWordmark({
  homeAria,
  className,
}: {
  homeAria: string;
  className?: string;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const labelRef = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const fit = () => {
      const track = trackRef.current;
      const label = labelRef.current;
      if (!track || !label) return;

      const trackW = track.clientWidth;
      if (trackW <= 0) return;

      label.style.fontSize = `${FIT_BASE_PX}px`;
      const textW = label.getBoundingClientRect().width;
      if (textW <= 0) return;

      const next = (trackW / textW) * FIT_BASE_PX;
      label.style.fontSize = `${next}px`;
    };

    const run = () => {
      void document.fonts?.ready.then(fit).catch(() => fit());
      fit();
    };

    run();
    const track = trackRef.current;
    if (!track) return;

    const ro = new ResizeObserver(() => fit());
    ro.observe(track);
    window.addEventListener("resize", fit);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", fit);
    };
  }, []);

  return (
    <div
      className={cn(
        landingContainerClass,
        "landing-footer-wordmark pt-10 pb-5 sm:pt-12 sm:pb-6 lg:pt-16 lg:pb-7",
        className,
      )}
    >
      <LocalizedLink
        href="/"
        className={cn(
          "block w-full rounded-lg text-center",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
        aria-label={homeAria}
        onClick={(event) => {
          event.preventDefault();
          scrollToLandingTop();
        }}
      >
        <div ref={trackRef} className="w-full overflow-hidden">
          <span className="m-0 block w-full leading-none">
            <span
              ref={labelRef}
              className="inline-block whitespace-nowrap font-semibold uppercase tracking-normal text-foreground"
            >
              {LABEL}
            </span>
          </span>
        </div>
      </LocalizedLink>
    </div>
  );
}
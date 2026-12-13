"use client";

import { CaretRight, Check } from "@phosphor-icons/react";
import {
  animate,
  motion,
  useMotionValue,
  useMotionValueEvent,
  useTransform,
  type AnimationPlaybackControls,
} from "framer-motion";
import { useEffect, useRef, useState } from "react";

import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/cn";

const THUMB = 42;
const PAD = 4;
/** Matches `px-14` on the label row — gradient stops align with track fill from the left. */
const LABEL_PAD_PX = 56;
const COMPLETE_RATIO = 0.88;

type SlideToConfirmProps = {
  label: string;
  confirmedLabel: string;
  /** Sync or async. Reject / return `false` to reset after a failed confirm. */
  onConfirm: () => void | boolean | Promise<void | boolean>;
  disabled?: boolean;
  loading?: boolean;
  /** Bump / change to reset the slider (e.g. sheet open). */
  resetKey?: string | number | boolean;
  className?: string;
};

/**
 * Primary CTA: drag thumb to the end to confirm.
 * Idle label → confirmed label at full travel (Telegram / wallet style).
 */
export function SlideToConfirm({
  label,
  confirmedLabel,
  onConfirm,
  disabled = false,
  loading = false,
  resetKey,
  className,
}: SlideToConfirmProps) {
  const trackRef = useRef<HTMLDivElement>(null);
  const firedRef = useRef(false);
  const animRef = useRef<AnimationPlaybackControls | null>(null);
  const [maxX, setMaxX] = useState(0);
  const [trackWidth, setTrackWidth] = useState(0);
  const [done, setDone] = useState(false);
  const [progress, setProgress] = useState(0);
  const x = useMotionValue(0);

  const resetToIdle = (opts?: { animate?: boolean }) => {
    animRef.current?.stop();
    animRef.current = null;
    firedRef.current = false;
    setDone(false);
    setProgress(0);
    if (opts?.animate === false) {
      x.set(0);
      return;
    }
    animRef.current = animate(x, 0, { type: "spring", stiffness: 520, damping: 42 });
  };

  useEffect(() => {
    resetToIdle({ animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when sheet/key changes
  }, [resetKey, x]);

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const measure = () => {
      const width = el.clientWidth;
      setTrackWidth(width);
      setMaxX(Math.max(0, width - THUMB - PAD * 2));
    };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  useMotionValueEvent(x, "change", (value) => {
    if (maxX <= 0) {
      setProgress(0);
      return;
    }
    setProgress(Math.min(1, Math.max(0, value / maxX)));
  });

  /** Thumb sits at `left-1` (PAD); fill reaches thumb’s right edge → full track at max drag. */
  const fillWidth = useTransform(x, (value) => value + THUMB + PAD * 2);

  const labelBackground = useTransform(fillWidth, (w) => {
    const stop = Math.max(0, w - LABEL_PAD_PX);
    return `linear-gradient(to right, var(--primary-foreground) 0px, var(--primary-foreground) ${stop}px, var(--primary) ${stop}px)`;
  });

  const finish = () => {
    if (firedRef.current || disabled || loading) return;
    firedRef.current = true;
    setDone(true);
    animRef.current?.stop();
    animRef.current = animate(x, maxX, { type: "spring", stiffness: 420, damping: 36 });

    void Promise.resolve()
      .then(() => onConfirm())
      .then((result) => {
        if (result === false) resetToIdle();
      })
      .catch(() => {
        resetToIdle();
      });
  };

  const locked = disabled || loading || done;
  const showConfirmed = done || progress >= COMPLETE_RATIO;
  const displayLabel = showConfirmed ? confirmedLabel : label;

  return (
    <div
      ref={trackRef}
      role="slider"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(progress * 100)}
      aria-valuetext={showConfirmed ? confirmedLabel : label}
      aria-disabled={locked || undefined}
      className={cn(
        "relative h-[50px] w-full touch-none select-none overflow-hidden rounded-full",
        "bg-primary/15",
        disabled && !loading && "opacity-60",
        className,
      )}
    >
      <motion.div
        className="pointer-events-none absolute inset-y-0 left-0 rounded-full bg-primary"
        style={{ width: fillWidth }}
        aria-hidden
      />

      <div className="pointer-events-none absolute inset-0 z-[1] flex items-center px-14" aria-hidden>
        {trackWidth > 0 ? (
          <motion.span
            className="w-full whitespace-nowrap text-center text-xs font-semibold"
            style={{
              backgroundImage: labelBackground,
              backgroundClip: "text",
              WebkitBackgroundClip: "text",
              color: "transparent",
              WebkitTextFillColor: "transparent",
            }}
          >
            {displayLabel}
          </motion.span>
        ) : (
          <span className="w-full whitespace-nowrap text-center text-xs font-semibold text-primary">
            {displayLabel}
          </span>
        )}
      </div>

      <motion.div
        drag={locked ? false : "x"}
        dragConstraints={{ left: 0, right: maxX }}
        dragElastic={0}
        dragMomentum={false}
        style={{ x }}
        onDragEnd={(_event, info) => {
          const current = x.get();
          if (maxX > 0 && (current >= maxX * COMPLETE_RATIO || info.velocity.x > 650)) {
            finish();
            return;
          }
          animRef.current?.stop();
          animRef.current = animate(x, 0, { type: "spring", stiffness: 520, damping: 42 });
        }}
        className={cn(
          "absolute left-1 top-1 z-[2] flex h-[42px] w-[42px] items-center justify-center",
          "rounded-full bg-primary text-primary-foreground shadow-sm",
          !locked && "cursor-grab active:cursor-grabbing",
        )}
      >
        {loading ? (
          <Spinner size={20} className="text-current" />
        ) : showConfirmed ? (
          <Check className="h-5 w-5" weight="bold" aria-hidden />
        ) : (
          <CaretRight className="h-5 w-5" weight="bold" aria-hidden />
        )}
      </motion.div>
    </div>
  );
}

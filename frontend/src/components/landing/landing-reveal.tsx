"use client";

import { motion, useInView, useReducedMotion } from "framer-motion";
import type { CSSProperties, HTMLAttributes, ReactNode } from "react";
import { createContext, useContext, useEffect, useRef, useState } from "react";

import {
  landingRevealContainer,
  landingRevealItem,
  landingRevealViewport,
  LANDING_REVEAL_SAFETY_MS,
} from "@/components/landing/landing-motion";
import { cn } from "@/lib/cn";

type CommonProps = {
  children: ReactNode;
  className?: string;
  id?: string;
  style?: CSSProperties;
};

function readPrefersReducedMotionMedia(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function usePrefersStaticLandingMotion(): boolean {
  const reduceMotion = useReducedMotion();
  const [mediaReduce, setMediaReduce] = useState(readPrefersReducedMotionMedia);

  useEffect(() => {
    if (reduceMotion === true) {
      return;
    }
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setMediaReduce(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, [reduceMotion]);

  return reduceMotion === true || mediaReduce;
}

type LandingRevealScope = {
  prefersStatic: boolean;
  showVisible: boolean;
};

const LandingRevealScopeContext = createContext<LandingRevealScope | null>(null);

/**
 * Scroll-reveal with fallbacks: reduced motion → static markup;
 * otherwise animate when in view, or show content after a safety timeout
 * (OEM “animations off”, blocked Web Animations, IntersectionObserver quirks).
 */
function useLandingRevealVisible<T extends HTMLElement = HTMLDivElement>() {
  const prefersStatic = usePrefersStaticLandingMotion();
  const ref = useRef<T>(null);
  const isInView = useInView(ref, landingRevealViewport);
  const [forceVisible, setForceVisible] = useState(false);

  useEffect(() => {
    if (prefersStatic) {
      return;
    }
    const safety = window.setTimeout(() => setForceVisible(true), LANDING_REVEAL_SAFETY_MS);
    return () => window.clearTimeout(safety);
  }, [prefersStatic]);

  const showVisible = prefersStatic || isInView || forceVisible;

  return { ref, prefersStatic, showVisible };
}

export function LandingReveal({
  children,
  className,
  delay = 0,
  id,
  style,
}: CommonProps & { delay?: number }) {
  const { ref, prefersStatic, showVisible } = useLandingRevealVisible<HTMLDivElement>();

  if (prefersStatic) {
    return (
      <div className={cn("landing-reveal", className)} id={id} style={style}>
        {children}
      </div>
    );
  }

  return (
    <motion.div
      ref={ref}
      className={cn("landing-reveal", className)}
      id={id}
      style={style}
      initial="hidden"
      animate={showVisible ? "visible" : "hidden"}
      variants={landingRevealItem}
      transition={{ delay }}
    >
      {children}
    </motion.div>
  );
}

export function LandingRevealGroup({
  children,
  className,
  as = "div",
  id,
  style,
  role,
  "aria-label": ariaLabel,
}: CommonProps & {
  as?: "div" | "ul" | "ol";
  role?: HTMLAttributes<HTMLElement>["role"];
  "aria-label"?: string;
}) {
  const { ref, prefersStatic, showVisible } = useLandingRevealVisible<HTMLElement>();
  const Component = motion[as];

  const scope: LandingRevealScope = { prefersStatic, showVisible };

  if (prefersStatic) {
    const Tag = as;
    return (
      <LandingRevealScopeContext.Provider value={scope}>
        <Tag className={cn("landing-reveal-group", className)} id={id} style={style} role={role} aria-label={ariaLabel}>
          {children}
        </Tag>
      </LandingRevealScopeContext.Provider>
    );
  }

  return (
    <LandingRevealScopeContext.Provider value={scope}>
      <Component
        // motion[as] ref type is a union; viewport node is any HTMLElement.
        ref={ref as never}
        className={cn("landing-reveal-group", className)}
        id={id}
        style={style}
        role={role}
        aria-label={ariaLabel}
        initial="hidden"
        animate={showVisible ? "visible" : "hidden"}
        variants={landingRevealContainer}
      >
        {children}
      </Component>
    </LandingRevealScopeContext.Provider>
  );
}

export function LandingRevealItem({
  children,
  className,
  as = "div",
  id,
  style,
}: CommonProps & {
  as?: "div" | "li" | "article" | "section";
}) {
  const scope = useContext(LandingRevealScopeContext);
  const own = useLandingRevealVisible<HTMLElement>();
  const prefersStatic = scope?.prefersStatic ?? own.prefersStatic;
  const showVisible = scope?.showVisible ?? own.showVisible;
  const ref = scope ? null : own.ref;
  const Component = motion[as];

  if (prefersStatic) {
    const Tag = as;
    return (
      <Tag className={cn("landing-reveal-item", className)} id={id} style={style}>
        {children}
      </Tag>
    );
  }

  return (
    <Component
      ref={ref as never}
      className={cn("landing-reveal-item", className)}
      id={id}
      style={style}
      initial="hidden"
      animate={showVisible ? "visible" : "hidden"}
      variants={landingRevealItem}
    >
      {children}
    </Component>
  );
}

function useLandingHeroEnterAnimates(): boolean {
  const prefersStatic = usePrefersStaticLandingMotion();
  return !prefersStatic;
}

/**
 * First screen — CSS-only enter animation (`.landing-hero-enter-item` in globals.css).
 * It must not wait for hydration: the H1 is the LCP element and has to be visible in the SSR HTML.
 */
export function LandingHeroEnter({ children, className, style }: CommonProps) {
  return (
    <div className={cn("landing-hero-enter", className)} style={style}>
      {children}
    </div>
  );
}

export function LandingHeroEnterItem({ children, className }: CommonProps) {
  const animates = useLandingHeroEnterAnimates();
  return (
    <div className={cn(animates && "landing-hero-enter-item", className)}>{children}</div>
  );
}
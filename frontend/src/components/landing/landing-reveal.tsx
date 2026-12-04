"use client";

import { motion, useReducedMotion } from "framer-motion";
import type { CSSProperties, HTMLAttributes, ReactNode } from "react";

import {
  landingHeroEnterContainer,
  landingRevealContainer,
  landingRevealItem,
  landingRevealViewport,
} from "@/components/landing/landing-motion";
import { cn } from "@/lib/cn";

type CommonProps = {
  children: ReactNode;
  className?: string;
  id?: string;
  style?: CSSProperties;
};

export function LandingReveal({
  children,
  className,
  delay = 0,
  id,
  style,
}: CommonProps & { delay?: number }) {
  const reduceMotion = useReducedMotion();

  if (reduceMotion) {
    return (
      <div className={cn("landing-reveal", className)} id={id} style={style}>
        {children}
      </div>
    );
  }

  return (
    <motion.div
      className={cn("landing-reveal", className)}
      id={id}
      style={style}
      initial="hidden"
      whileInView="visible"
      viewport={landingRevealViewport}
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
  const reduceMotion = useReducedMotion();
  const Component = motion[as];

  if (reduceMotion) {
    const Tag = as;
    return (
      <Tag className={cn("landing-reveal-group", className)} id={id} style={style} role={role} aria-label={ariaLabel}>
        {children}
      </Tag>
    );
  }

  return (
    <Component
      className={cn("landing-reveal-group", className)}
      id={id}
      style={style}
      role={role}
      aria-label={ariaLabel}
      initial="hidden"
      whileInView="visible"
      viewport={landingRevealViewport}
      variants={landingRevealContainer}
    >
      {children}
    </Component>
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
  const reduceMotion = useReducedMotion();
  const Component = motion[as];

  if (reduceMotion) {
    const Tag = as;
    return (
      <Tag className={cn("landing-reveal-item", className)} id={id} style={style}>
        {children}
      </Tag>
    );
  }

  return (
    <Component
      className={cn("landing-reveal-item", className)}
      id={id}
      style={style}
      initial="hidden"
      whileInView="visible"
      viewport={landingRevealViewport}
      variants={landingRevealItem}
    >
      {children}
    </Component>
  );
}

/** First screen — play once on mount (after splash), not on scroll. */
export function LandingHeroEnter({ children, className, style }: CommonProps) {
  const reduceMotion = useReducedMotion();

  if (reduceMotion) {
    return (
      <div className={cn("landing-hero-enter", className)} style={style}>
        {children}
      </div>
    );
  }

  return (
    <motion.div
      className={cn("landing-hero-enter", className)}
      style={style}
      initial="hidden"
      animate="visible"
      variants={landingHeroEnterContainer}
    >
      {children}
    </motion.div>
  );
}

export function LandingHeroEnterItem({ children, className }: CommonProps) {
  const reduceMotion = useReducedMotion();

  if (reduceMotion) {
    return <div className={className}>{children}</div>;
  }

  return (
    <motion.div className={className} variants={landingRevealItem}>
      {children}
    </motion.div>
  );
}
import type { Transition, Variants } from "framer-motion";

import { LANDING_HEADER_HEIGHT_PX } from "@/components/landing/landing-layout";

export const LANDING_REVEAL_Y = 16;
export const LANDING_REVEAL_DURATION = 0.5;
export const LANDING_REVEAL_STAGGER = 0.1;
export const LANDING_HERO_STAGGER = 0.12;

const easeOut: Transition["ease"] = [0, 0, 0.2, 1];

export const landingRevealViewport = {
  once: true,
  amount: 0.2,
  margin: `-${LANDING_HEADER_HEIGHT_PX + 8}px 0px -8% 0px`,
} as const;

export const landingRevealItem: Variants = {
  hidden: {
    opacity: 0,
    y: LANDING_REVEAL_Y,
  },
  visible: {
    opacity: 1,
    y: 0,
    transition: {
      duration: LANDING_REVEAL_DURATION,
      ease: easeOut,
    },
  },
};

export const landingRevealContainer: Variants = {
  hidden: {},
  visible: {
    transition: {
      staggerChildren: LANDING_REVEAL_STAGGER,
      delayChildren: 0.02,
    },
  },
};

export const landingHeroEnterContainer: Variants = {
  hidden: {},
  visible: {
    transition: {
      staggerChildren: LANDING_HERO_STAGGER,
      delayChildren: 0.05,
    },
  },
};
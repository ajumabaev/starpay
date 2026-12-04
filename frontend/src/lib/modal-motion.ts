import type { TargetAndTransition, Transition } from "framer-motion";

/** Desktop centered modal — own enter / exit motion (bottom sheet keeps its slide). */

const ENTER_EASE: Transition["ease"] = [0.16, 1, 0.3, 1];
const EXIT_EASE: Transition["ease"] = [0.4, 0, 1, 1];

export const MODAL_BACKDROP_MOTION: {
  initial: TargetAndTransition;
  animate: TargetAndTransition;
  exit: TargetAndTransition;
} = {
  initial: { opacity: 0 },
  animate: { opacity: 1, transition: { duration: 0.22, ease: "easeOut" } },
  exit: { opacity: 0, transition: { duration: 0.16, ease: "easeIn" } },
};

export const MODAL_PANEL_MOTION: {
  initial: TargetAndTransition;
  animate: TargetAndTransition;
  exit: TargetAndTransition;
} = {
  initial: { opacity: 0, scale: 0.94 },
  // `y: 0` is explicit: a modal mounted open before the desktop flag resolves
  // starts from the sheet's `y: 100%` and must be pulled back to center.
  animate: {
    opacity: 1,
    scale: 1,
    y: 0,
    transition: { duration: 0.26, ease: ENTER_EASE },
  },
  exit: {
    opacity: 0,
    scale: 0.97,
    y: 0,
    transition: { duration: 0.14, ease: EXIT_EASE },
  },
};

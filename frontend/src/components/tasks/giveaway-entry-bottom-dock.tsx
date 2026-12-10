"use client";

import { useLayoutEffect, useRef } from "react";
import { useSyncExternalStore } from "react";

import { GiveawayEntryPanel, type GiveawayEntryPanelLabels } from "@/components/tasks/giveaway-entry-panel";
import { useVirtualKeyboardOpen } from "@/lib/hooks/use-virtual-keyboard";
import { getActiveOverlayHidesNav, subscribeOverlay } from "@/lib/overlay-store";
import {
  setGiveawayEntryDockActive,
} from "@/lib/giveaway-entry-dock-store";
import { cn } from "@/lib/cn";
const CLEARANCE_VAR = "--giveaway-entry-dock-clearance";

type Props = {
  active: boolean;
  labels: GiveawayEntryPanelLabels;
  availableTickets: number;
  ticketCount: number;
  minTickets: number;
  insufficient: boolean;
  incrementDisabled?: boolean;
  ticketsInGiveaway?: number;
  onDecrement: () => void;
  onIncrement: () => void;
  onEnter?: () => void;
  entering?: boolean;
};

function useDockChromeHidden() {
  const overlay = useSyncExternalStore(
    subscribeOverlay,
    () => getActiveOverlayHidesNav(),
    () => false,
  );
  const keyboard = useVirtualKeyboardOpen();
  return overlay || keyboard;
}

export function GiveawayEntryBottomDock({
  active,
  labels,
  availableTickets,
  ticketCount,
  minTickets,
  insufficient,
  incrementDisabled,
  ticketsInGiveaway,
  onDecrement,
  onIncrement,
  onEnter,
  entering,
}: Props) {
  const frameRef = useRef<HTMLElement>(null);
  const hidden = useDockChromeHidden();

  useLayoutEffect(() => {
    setGiveawayEntryDockActive(active && !hidden);
    return () => setGiveawayEntryDockActive(false);
  }, [active, hidden]);

  useLayoutEffect(() => {
    if (!active || hidden) {
      document.documentElement.style.removeProperty(CLEARANCE_VAR);
      return;
    }
    const el = frameRef.current;
    if (!el) return;

    const sync = () => {
      const h = el.getBoundingClientRect().height;
      document.documentElement.style.setProperty(
        CLEARANCE_VAR,
        `calc(${Math.ceil(h)}px + var(--mobile-bottom-nav-offset) + env(safe-area-inset-bottom, 0px) + var(--tg-safe-bottom, 0px) + var(--tg-content-safe-bottom, 0px) + 0.5rem)`,
      );
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    return () => {
      ro.disconnect();
      document.documentElement.style.removeProperty(CLEARANCE_VAR);
    };
  }, [active, hidden]);

  if (!active || hidden) return null;

  return (
    <nav
      ref={frameRef}
      className={cn(
        "starpay-fixed-frame starpay-keyboard-hide fixed z-40 shrink-0 lg:hidden",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
        "rounded-[20px] border-t border-border-subtle bg-header p-4 shadow-[var(--nav-float-shadow)]",
      )}
      aria-label="Giveaway participation"
      style={{ paddingBottom: "max(1rem, env(safe-area-inset-bottom, 0px))" }}
    >
      <GiveawayEntryPanel
        labels={labels}
        availableTickets={availableTickets}
        ticketCount={ticketCount}
        minTickets={minTickets}
        insufficient={insufficient}
        incrementDisabled={incrementDisabled}
        ticketsInGiveaway={ticketsInGiveaway}
        onDecrement={onDecrement}
        onIncrement={onIncrement}
        onEnter={onEnter}
        entering={entering}
      />
    </nav>
  );
}
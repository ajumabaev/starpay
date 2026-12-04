"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useState,
} from "react";

import {
  APP_DESKTOP_MQ,
  APP_SIDEBAR_ICON_WIDTH,
  APP_SIDEBAR_DEFAULT_WIDTH,
  APP_SIDEBAR_ICON_MODE_MAX,
  clampAppSidebarWidth,
  isAppDesktopViewport,
  isAppSidebarIconMode,
  markAppSidebarReady,
  persistAppSidebarOpen,
  persistAppSidebarWidth,
  readStoredAppSidebarExpandedWidth,
  readStoredAppSidebarOpen,
} from "@/lib/app-sidebar";

export function useAppSidebarState(enabled: boolean) {
  const [open, setOpen] = useState(false);
  const [width, setWidth] = useState(APP_SIDEBAR_DEFAULT_WIDTH);
  const [ready, setReady] = useState(false);
  const [desktop, setDesktop] = useState(false);

  const setOffsetPx = useCallback((px: number) => {
    if (typeof document === "undefined") return;
    const value = `${px}px`;
    document.documentElement.style.setProperty("--sidebar-offset", value);
    document.documentElement.style.setProperty("--sidebar-boot-offset", value);
  }, []);

  useLayoutEffect(() => {
    if (!enabled) {
      setReady(true);
      setOffsetPx(0);
      return;
    }

    const isDesktop = isAppDesktopViewport();
    setDesktop(isDesktop);
    const preferOpen = readStoredAppSidebarOpen();
    const storedWidth = readStoredAppSidebarExpandedWidth();

    if (isDesktop) {
      if (preferOpen) {
        setWidth(storedWidth);
        setOpen(true);
        setOffsetPx(storedWidth);
      } else {
        setWidth(APP_SIDEBAR_ICON_WIDTH);
        setOpen(true);
        setOffsetPx(APP_SIDEBAR_ICON_WIDTH);
      }
    } else {
      setWidth(storedWidth);
      setOpen(false);
      setOffsetPx(0);
    }

    setReady(true);
    markAppSidebarReady();

    const mq = window.matchMedia(APP_DESKTOP_MQ);
    const onChange = () => {
      const nextDesktop = mq.matches;
      setDesktop(nextDesktop);
      if (nextDesktop) {
        const expanded = readStoredAppSidebarOpen();
        if (expanded) {
          const w = readStoredAppSidebarExpandedWidth();
          setWidth(w);
          setOpen(true);
          setOffsetPx(w);
        } else {
          setWidth(APP_SIDEBAR_ICON_WIDTH);
          setOpen(true);
          setOffsetPx(APP_SIDEBAR_ICON_WIDTH);
        }
      } else {
        setOpen(false);
        setOffsetPx(0);
      }
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [enabled, setOffsetPx]);

  const toggle = useCallback(() => {
    if (!enabled) return;
    if (isAppDesktopViewport()) {
      if (isAppSidebarIconMode(width)) {
        const w = readStoredAppSidebarExpandedWidth();
        setWidth(w);
        persistAppSidebarOpen(true);
        persistAppSidebarWidth(w);
        setOffsetPx(w);
        return;
      }
      if (width > APP_SIDEBAR_ICON_MODE_MAX) {
        persistAppSidebarWidth(width);
      }
      setWidth(APP_SIDEBAR_ICON_WIDTH);
      persistAppSidebarOpen(false);
      setOffsetPx(APP_SIDEBAR_ICON_WIDTH);
      return;
    }
    setOpen((prev) => !prev);
  }, [enabled, setOffsetPx, width]);

  const close = useCallback(() => {
    if (!enabled) return;
    if (isAppDesktopViewport()) return;
    setOpen(false);
  }, [enabled]);

  const onWidthChange = useCallback(
    (next: number) => {
      const clamped = clampAppSidebarWidth(next);
      setWidth(clamped);
      if (enabled && desktop && open) {
        setOffsetPx(clamped);
      }
    },
    [desktop, enabled, open, setOffsetPx],
  );

  const commitWidth = useCallback(
    (next: number) => {
      const clamped = clampAppSidebarWidth(next);
      // Dragged down to the rail range: snap to the rail and remember "collapsed", so the toggle
      // button and the next reload agree with what the user sees.
      const collapsed = isAppSidebarIconMode(clamped);
      onWidthChange(collapsed ? APP_SIDEBAR_ICON_WIDTH : clamped);
      persistAppSidebarOpen(!collapsed);
      if (!collapsed) persistAppSidebarWidth(clamped);
    },
    [onWidthChange],
  );

  return {
    enabled,
    desktop,
    open,
    width,
    ready,
    toggle,
    close,
    onWidthChange,
    commitWidth,
  };
}
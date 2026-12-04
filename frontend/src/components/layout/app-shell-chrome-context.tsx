"use client";

import { createContext, useContext, type ReactNode } from "react";

export type AppShellChromeContextValue = {
  desktopSidebar: boolean;
  sidebarOpen: boolean;
  /** Desktop lg+: false when sidebar is collapsed to icon rail. */
  sidebarExpanded: boolean;
  onSidebarToggle: () => void;
};

const AppShellChromeContext = createContext<AppShellChromeContextValue | null>(null);

export function AppShellChromeProvider({
  value,
  children,
}: {
  value: AppShellChromeContextValue;
  children: ReactNode;
}) {
  return <AppShellChromeContext.Provider value={value}>{children}</AppShellChromeContext.Provider>;
}

export function useAppShellChrome(): AppShellChromeContextValue {
  const ctx = useContext(AppShellChromeContext);
  return (
    ctx ?? {
      desktopSidebar: false,
      sidebarOpen: false,
      sidebarExpanded: false,
      onSidebarToggle: () => undefined,
    }
  );
}
"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { trackRoutePageView } from "@/lib/analytics";

/** Emit page_view on client navigations after the initial session_start view. */
export function AnalyticsRouteTracker() {
  const { user } = useAuth();
  const pathname = usePathname();
  const skipFirst = useRef(true);
  const lastPath = useRef<string>("");

  useEffect(() => {
    if (!user) {
      skipFirst.current = true;
      lastPath.current = "";
      return;
    }
    if (skipFirst.current) {
      skipFirst.current = false;
      lastPath.current = pathname || "";
      return;
    }
    if (!pathname || pathname === lastPath.current) return;
    lastPath.current = pathname;
    trackRoutePageView(pathname);
  }, [pathname, user]);

  return null;
}

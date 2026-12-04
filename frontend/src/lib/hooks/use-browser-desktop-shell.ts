"use client";

import { useLayoutEffect, useState } from "react";

import { APP_DESKTOP_MQ } from "@/lib/app-sidebar";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

/** Desktop browser chrome (sidebar header) — false in Mini App and below lg. */
export function useBrowserDesktopShell(): boolean {
  const [value, setValue] = useState(false);

  useLayoutEffect(() => {
    const mq = window.matchMedia(APP_DESKTOP_MQ);
    const sync = () => setValue(mq.matches && !isTelegramMiniApp());
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  return value;
}
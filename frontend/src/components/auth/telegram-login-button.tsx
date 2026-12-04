"use client";

import { useEffect, useRef } from "react";

import type { Me } from "@/components/auth-provider";
import { completeTelegramWidgetLogin, type TelegramWidgetUser } from "@/lib/telegram-widget-auth";

declare global {
  interface Window {
    onStarPayTelegramAuth?: (user: TelegramWidgetUser) => void;
  }
}

export function TelegramLoginButton({
  botUsername,
  onSignedIn,
}: {
  botUsername: string;
  onSignedIn: (user: Me) => void;
}) {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!botUsername || !hostRef.current) return;
    window.onStarPayTelegramAuth = async (user) => {
      const me = await completeTelegramWidgetLogin(user);
      if (me) onSignedIn(me);
    };
    const script = document.createElement("script");
    script.src = "https://telegram.org/js/telegram-widget.js?22";
    script.async = true;
    script.setAttribute("data-telegram-login", botUsername);
    script.setAttribute("data-size", "large");
    script.setAttribute("data-radius", "8");
    script.setAttribute("data-onauth", "onStarPayTelegramAuth(user)");
    script.setAttribute("data-request-access", "write");
    hostRef.current.replaceChildren(script);
    return () => {
      delete window.onStarPayTelegramAuth;
    };
  }, [botUsername, onSignedIn]);

  if (!botUsername) return null;
  return <div ref={hostRef} className="flex justify-center" />;
}
"use client";

import type { ReactNode } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";
import { telegramBotUrl } from "@/lib/telegram-bot-link";

export type StatusKind =
  | "offline"
  | "fatal"
  | "maintenance"
  | "blocked"
  | "denied"
  | "not_found"
  | "session_expired";

function reopenTelegramMiniApp(botUsername?: string | null) {
  const openUrl = telegramBotUrl(botUsername);
  const tg = (
    window as Window & {
      Telegram?: { WebApp?: { close?: () => void; openTelegramLink?: (url: string) => void } };
    }
  ).Telegram?.WebApp;
  if (openUrl && tg?.openTelegramLink) {
    try {
      tg.openTelegramLink(openUrl);
    } catch {
      // fall through
    }
  }
  if (openUrl) {
    window.location.href = openUrl;
    return;
  }
  try {
    tg?.close?.();
  } catch {
    // ignore
  }
  window.location.reload();
}

export function StatusPage({
  kind,
  locale,
  botUsername,
  supportUrl,
  onRetry,
  className,
}: {
  kind: StatusKind;
  locale: Locale;
  botUsername?: string | null;
  supportUrl?: string | null;
  /** Custom retry (e.g. Next.js error reset). Defaults to full reload. */
  onRetry?: () => void;
  className?: string;
}) {
  const t = dictionaries[locale];
  const openUrl = kind === "denied" ? telegramBotUrl(botUsername) : null;

  const copy: Record<StatusKind, { title: string; text: string; cta?: string }> = {
    offline: { title: t.offlineTitle, text: t.offlineText, cta: t.offlineCta },
    fatal: { title: t.fatalTitle, text: t.fatalText, cta: t.fatalCta },
    maintenance: { title: t.maintenanceTitle, text: t.maintenanceText, cta: t.maintenanceCta },
    blocked: { title: t.blockedTitle, text: t.blockedText },
    denied: {
      title: t.telegramRequiredTitle,
      text: t.telegramRequired,
      cta: openUrl ? t.telegramOpenCta : undefined,
    },
    not_found: { title: t.notFoundTitle, text: t.notFoundText, cta: t.notFoundCta },
    session_expired: {
      title: t.sessionExpiredTitle,
      text: t.sessionExpiredText,
      cta: t.sessionExpiredCta,
    },
  };

  const { title, text, cta } = copy[kind];

  const retry = () => {
    if (onRetry) {
      onRetry();
      return;
    }
    window.location.reload();
  };

  let actions: ReactNode = null;
  if (kind === "offline" || kind === "fatal" || kind === "maintenance") {
    actions = (
      <div className="mt-2 flex w-full max-w-[16rem] flex-col gap-2">
        <Button className="w-full" onClick={retry}>
          {cta}
        </Button>
        {kind === "fatal" && supportUrl ? (
          <Button
            className="w-full"
            variant="ghost"
            onClick={() => {
              window.open(supportUrl, "_blank", "noopener,noreferrer");
            }}
          >
            {t.supportCta}
          </Button>
        ) : null}
      </div>
    );
  } else if (kind === "denied" && openUrl) {
    actions = (
      <Button
        className="mt-2 w-full max-w-[16rem]"
        onClick={() => {
          window.location.href = openUrl;
        }}
      >
        {cta}
      </Button>
    );
  } else if (kind === "not_found") {
    actions = (
      <Button
        className="mt-2 w-full max-w-[16rem]"
        onClick={() => {
          window.location.assign(`/${locale}`);
        }}
      >
        {cta}
      </Button>
    );
  } else if (kind === "session_expired") {
    actions = (
      <div className="mt-2 flex w-full max-w-[16rem] flex-col gap-2">
        <Button className="w-full" onClick={() => reopenTelegramMiniApp(botUsername)}>
          {cta}
        </Button>
        <Button className="w-full" variant="ghost" onClick={retry}>
          {t.sessionExpiredReload}
        </Button>
      </div>
    );
  } else if (kind === "blocked" && supportUrl) {
    actions = (
      <Button
        className="mt-2 w-full max-w-[16rem]"
        onClick={() => {
          window.open(supportUrl, "_blank", "noopener,noreferrer");
        }}
      >
        {t.supportCta}
      </Button>
    );
  }

  return (
    <main
      className={cn(
        "relative mx-auto flex min-h-dvh w-full max-w-[var(--app-shell-max-width)] flex-col items-center justify-center",
        "bg-background px-6 py-10 text-center",
        className,
      )}
      role="alert"
    >
      <div
        className="pointer-events-none absolute inset-0 opacity-80"
        style={{
          background:
            "radial-gradient(90% 55% at 50% 0%, color-mix(in srgb, var(--primary) 14%, transparent) 0%, transparent 70%)",
        }}
        aria-hidden
      />

      <div className="relative z-10 flex w-full max-w-[22rem] flex-col items-center gap-4">
        <StarPayLogo className="mb-1 h-10 w-10" />
        <h1 className="text-xl font-bold tracking-tight text-foreground sm:text-2xl">{title}</h1>
        <p className="text-sm leading-relaxed text-muted-foreground">{text}</p>
        {actions}
      </div>
    </main>
  );
}

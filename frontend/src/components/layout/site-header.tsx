"use client";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { useAuth } from "@/components/auth-provider";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { normalizeExternalUrl } from "@/lib/navigation/external-links";

export function SiteHeader() {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const supportUrl = normalizeExternalUrl(publicConfig?.support_url);

  return (
    <header
      className={cn(
        "starpay-fixed-frame fixed top-0 z-40 flex h-[var(--header-height)] w-full shrink-0 items-center",
        "bg-header px-[var(--space-page-x)]",
      )}
    >
      <div className="flex w-full items-center justify-between gap-4">
        <LocalizedLink
          href="/"
          prefetch
          className={cn(
            "flex shrink-0 items-center gap-2.5 rounded-[6px] pl-1 pr-3",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
          aria-label="StarPay home"
        >
          <StarPayLogo className="h-8 w-8" />
          <span className="truncate text-xl font-bold tracking-tight text-foreground">StarPay</span>
        </LocalizedLink>

        {supportUrl ? (
          <a
            href={supportUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-[6px] px-2 py-1 text-xs font-medium text-muted-foreground transition hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {t.support}
          </a>
        ) : null}
      </div>
    </header>
  );
}

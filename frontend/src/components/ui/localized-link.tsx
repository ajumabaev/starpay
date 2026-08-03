"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, type ComponentProps } from "react";

import { useLocaleContext } from "@/components/locale-provider";
import { localizePath } from "@/lib/i18n/locale";

type LocalizedLinkProps = ComponentProps<typeof Link>;

/** Locale-aware Link. Prefetch is on by default for SPA-fast navigations. */
export function LocalizedLink({ href, prefetch = true, ...rest }: LocalizedLinkProps) {
  const { locale } = useLocaleContext();
  const localizedHref = typeof href === "string" ? localizePath(href, locale) : href;

  return <Link href={localizedHref} prefetch={prefetch} {...rest} />;
}

export function useLocalizedRouter() {
  const router = useRouter();
  const { locale } = useLocaleContext();

  return useMemo(
    () => ({
      push: (href: string) => router.push(localizePath(href, locale)),
      replace: (href: string) => router.replace(localizePath(href, locale)),
      back: () => router.back(),
      forward: () => router.forward(),
      refresh: () => router.refresh(),
      prefetch: (href: string) => router.prefetch(localizePath(href, locale)),
    }),
    [locale, router],
  );
}

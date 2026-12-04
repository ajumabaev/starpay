"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";

import { LocalizedLink } from "@/components/ui/localized-link";
import { landingShopCtaClassName } from "@/components/landing/landing-button-class";
import { cn } from "@/lib/cn";
import { LANDING_SHOP_PATH } from "@/lib/landing-urls";

export function LandingShopCta({
  children,
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { children: ReactNode }) {
  return (
    <button type={type} className={cn(landingShopCtaClassName, className)} {...props}>
      {children}
    </button>
  );
}

export function LandingShopLink({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <LocalizedLink href={LANDING_SHOP_PATH} className={cn(landingShopCtaClassName, className)}>
      {children}
    </LocalizedLink>
  );
}
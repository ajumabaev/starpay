"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";

import { landingShopCtaClassName } from "@/components/landing/landing-button-class";
import { cn } from "@/lib/cn";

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
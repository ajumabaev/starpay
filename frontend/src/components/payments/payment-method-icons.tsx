import type { ReactNode } from "react";

import type { PaymentMethodId } from "@/lib/payment-methods";
import { cn } from "@/lib/cn";

function IconShell({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full bg-surface-elevated",
        className,
      )}
      aria-hidden
    >
      {children}
    </span>
  );
}

/** Uzbekistan flag (approx) for P2P. */
export function UzFlagIcon({ className }: { className?: string }) {
  return (
    <IconShell className={className}>
      <svg viewBox="0 0 36 36" className="h-7 w-7" role="img">
        <rect width="36" height="12" y="0" fill="#1EB53A" />
        <rect width="36" height="12" y="12" fill="#FFFFFF" />
        <rect width="36" height="12" y="24" fill="#0099B5" />
        <rect width="36" height="2" y="11" fill="#CE1126" />
        <rect width="36" height="2" y="23" fill="#CE1126" />
        <circle cx="8" cy="6" r="3.2" fill="#FFFFFF" />
        <circle cx="9.2" cy="6" r="2.6" fill="#1EB53A" />
      </svg>
    </IconShell>
  );
}

export function ClickIcon({ className }: { className?: string }) {
  return (
    <IconShell className={cn("bg-[#00ADEF]/15", className)}>
      <span className="text-[10px] font-bold tracking-tight text-[#00ADEF]">Click</span>
    </IconShell>
  );
}

export function PaymeIcon({ className }: { className?: string }) {
  return (
    <IconShell className={cn("bg-[#00CCCC]/15", className)}>
      <span className="text-[9px] font-bold tracking-tight text-[#00AAAA]">Payme</span>
    </IconShell>
  );
}

export function CardIntlIcon({ className }: { className?: string }) {
  return (
    <IconShell className={className}>
      <svg viewBox="0 0 24 24" className="h-5 w-5 text-foreground" fill="none" stroke="currentColor" strokeWidth="1.75">
        <rect x="2.5" y="5" width="19" height="14" rx="2.5" />
        <path d="M2.5 10h19" />
        <path d="M7 15h4" strokeLinecap="round" />
      </svg>
    </IconShell>
  );
}

export function CardRuIcon({ className }: { className?: string }) {
  return (
    <IconShell className={className}>
      <svg viewBox="0 0 36 36" className="h-7 w-7" role="img">
        <rect width="36" height="12" y="0" fill="#FFFFFF" />
        <rect width="36" height="12" y="12" fill="#0039A6" />
        <rect width="36" height="12" y="24" fill="#D52B1E" />
      </svg>
    </IconShell>
  );
}

export function PaymentMethodIcon({
  id,
  className,
}: {
  id: PaymentMethodId;
  className?: string;
}) {
  if (id === "p2p_uz") return <UzFlagIcon className={className} />;
  if (id === "click") return <ClickIcon className={className} />;
  if (id === "payme") return <PaymeIcon className={className} />;
  if (id === "whop_card") return <CardIntlIcon className={className} />;
  return <CardRuIcon className={className} />;
}

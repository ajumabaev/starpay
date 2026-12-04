import type { ButtonHTMLAttributes, ReactNode } from "react";

import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/cn";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode;
  variant?: "primary" | "ghost";
  size?: "md" | "sm";
  loading?: boolean;
}

export function Button({
  children,
  className,
  variant = "primary",
  size = "md",
  type = "button",
  loading = false,
  disabled,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-full font-semibold transition",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        "disabled:pointer-events-none disabled:opacity-60",
        "active:scale-[0.98]",
        size === "md" && "h-[50px] px-5 text-xs",
        size === "sm" && "h-9 px-3 text-xs",
        variant === "primary" &&
          "bg-primary !text-primary-foreground hover:bg-primary-hover",
        variant === "ghost" && "bg-surface-elevated text-foreground hover:bg-surface-hover",
        className,
      )}
      {...props}
    >
      {loading ? (
        <Spinner size={size === "sm" ? 18 : 22} className="text-current" />
      ) : (
        children
      )}
    </button>
  );
}

"use client";

import { useLayoutEffect, useRef, useState } from "react";

import { cn } from "@/lib/cn";

/** Default 14px → 13px → minimum 12px when the line would overflow. */
const FONT_PX = [14, 13, 12] as const;

type ShrinkToFitTextProps = {
  children: string;
  className?: string;
  as?: "span" | "p";
};

export function ShrinkToFitText({ children, className, as: Tag = "span" }: ShrinkToFitTextProps) {
  const ref = useRef<HTMLSpanElement | HTMLParagraphElement>(null);
  const [fontPx, setFontPx] = useState<(typeof FONT_PX)[number]>(FONT_PX[0]);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;

    const fit = () => {
      const saved = el.style.fontSize;
      let chosen: (typeof FONT_PX)[number] = FONT_PX[FONT_PX.length - 1];
      for (const px of FONT_PX) {
        el.style.fontSize = `${px}px`;
        if (el.scrollWidth <= el.clientWidth + 1) {
          chosen = px;
          break;
        }
      }
      el.style.fontSize = saved;
      setFontPx(chosen);
    };

    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    const parent = el.parentElement;
    if (parent) ro.observe(parent);
    return () => ro.disconnect();
  }, [children]);

  return (
    <Tag
      ref={ref as never}
      className={cn("min-w-0 whitespace-nowrap", className)}
      style={{ fontSize: fontPx }}
    >
      {children}
    </Tag>
  );
}
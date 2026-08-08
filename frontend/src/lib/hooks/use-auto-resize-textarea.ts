"use client";

import { type RefObject, useLayoutEffect } from "react";

const DEFAULT_MIN_HEIGHT_PX = 48;
const SINGLE_LINE_BORDER_RADIUS = "9999px";
const MULTILINE_BORDER_RADIUS = "16px";

/** Grow a textarea with its content (premium-service behavior). */
export function useAutoResizeTextarea(
  ref: RefObject<HTMLTextAreaElement | null>,
  value: string,
  maxRows: number,
  minHeightPx = DEFAULT_MIN_HEIGHT_PX,
) {
  useLayoutEffect(() => {
    const textarea = ref.current;
    if (!textarea) return;

    textarea.style.height = "auto";

    const style = getComputedStyle(textarea);
    const lineHeight = Number.parseFloat(style.lineHeight) || 19;
    const maxHeight = minHeightPx + lineHeight * Math.max(0, maxRows - 1);

    const contentHeight = Math.max(textarea.scrollHeight, minHeightPx);
    const nextHeight = Math.min(contentHeight, maxHeight);
    const isMultiline = nextHeight > minHeightPx + 1;

    textarea.style.height = `${nextHeight}px`;
    textarea.style.borderRadius = isMultiline
      ? MULTILINE_BORDER_RADIUS
      : SINGLE_LINE_BORDER_RADIUS;
    textarea.style.overflowY = contentHeight > maxHeight ? "auto" : "hidden";
  }, [ref, value, maxRows, minHeightPx]);
}

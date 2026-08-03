/**
 * Ref-counted body scroll lock for overlays (modal / action sheet).
 * Uses position:fixed (Telegram / iOS WebView safe) plus overflow hidden.
 */

let lockCount = 0;
let savedScrollY = 0;
let savedBodyStyle: Partial<CSSStyleDeclaration> | null = null;
let savedHtmlOverflow = "";

function scrollbarGap(): number {
  if (typeof window === "undefined") return 0;
  return Math.max(0, window.innerWidth - document.documentElement.clientWidth);
}

export function lockBodyScroll() {
  if (typeof document === "undefined") return;
  lockCount += 1;
  if (lockCount > 1) return;

  const body = document.body;
  const html = document.documentElement;
  savedScrollY = window.scrollY || window.pageYOffset || 0;
  savedHtmlOverflow = html.style.overflow;
  savedBodyStyle = {
    overflow: body.style.overflow,
    position: body.style.position,
    top: body.style.top,
    left: body.style.left,
    right: body.style.right,
    width: body.style.width,
    paddingRight: body.style.paddingRight,
    touchAction: body.style.touchAction,
  };

  const gap = scrollbarGap();
  html.style.overflow = "hidden";
  body.style.overflow = "hidden";
  body.style.position = "fixed";
  body.style.top = `-${savedScrollY}px`;
  body.style.left = "0";
  body.style.right = "0";
  body.style.width = "100%";
  body.style.touchAction = "none";
  if (gap > 0) {
    body.style.paddingRight = `${gap}px`;
  }
}

export function unlockBodyScroll() {
  if (typeof document === "undefined") return;
  if (lockCount === 0) return;
  lockCount -= 1;
  if (lockCount > 0) return;

  const body = document.body;
  const html = document.documentElement;
  html.style.overflow = savedHtmlOverflow;

  if (savedBodyStyle) {
    body.style.overflow = savedBodyStyle.overflow ?? "";
    body.style.position = savedBodyStyle.position ?? "";
    body.style.top = savedBodyStyle.top ?? "";
    body.style.left = savedBodyStyle.left ?? "";
    body.style.right = savedBodyStyle.right ?? "";
    body.style.width = savedBodyStyle.width ?? "";
    body.style.paddingRight = savedBodyStyle.paddingRight ?? "";
    body.style.touchAction = savedBodyStyle.touchAction ?? "";
  }
  savedBodyStyle = null;
  window.scrollTo(0, savedScrollY);
}

/**
 * Ref-counted body scroll lock for overlays (modal / action sheet).
 *
 * Avoids `position: fixed` + `top: -scrollY`: with Telegram's `height: 100%`
 * that leaves an uncovered strip at the bottom of the viewport (shows as a
 * black bar behind translucent overlay backdrops).
 *
 * Instead: overflow hidden on html/body (scrollY stays put → header chrome
 * does not flash) plus a non-passive touchmove guard outside overlay panels.
 */

const HEADER_SCROLL_RANGE_PX = 150;

let lockCount = 0;
let savedScrollY = 0;
let savedBodyStyle: Partial<CSSStyleDeclaration> | null = null;
let savedHtmlOverflow = "";
let savedHtmlOverscroll = "";
let savedBodyOverscroll = "";
let touchGuardAttached = false;

function headerScrollProgress(scrollY: number): number {
  return Math.min(Math.max(scrollY / HEADER_SCROLL_RANGE_PX, 0), 1);
}

function freezeHeaderProgress(progress: number) {
  const html = document.documentElement;
  html.style.setProperty("--header-scroll-lock-progress", String(progress));
  html.querySelectorAll<HTMLElement>(".starpay-header-scroll-bg").forEach((el) => {
    el.style.setProperty("--header-scroll-progress", String(progress));
  });
}

/** Allow vertical scroll inside overlay panels; block background rubber-band. */
function isOverlayScrollTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  // Only the panel itself — not the dimmed backdrop (also inside the portal root).
  return Boolean(target.closest("[data-overlay-scroll]"));
}

function onTouchMoveGuard(event: TouchEvent) {
  if (isOverlayScrollTarget(event.target)) return;
  event.preventDefault();
}

function attachTouchGuard() {
  if (touchGuardAttached) return;
  document.addEventListener("touchmove", onTouchMoveGuard, { passive: false });
  touchGuardAttached = true;
}

function detachTouchGuard() {
  if (!touchGuardAttached) return;
  document.removeEventListener("touchmove", onTouchMoveGuard);
  touchGuardAttached = false;
}

export function isBodyScrollLocked(): boolean {
  return lockCount > 0;
}

export function lockBodyScroll() {
  if (typeof document === "undefined") return;
  lockCount += 1;
  if (lockCount > 1) return;

  const body = document.body;
  const html = document.documentElement;
  savedScrollY = window.scrollY || window.pageYOffset || 0;
  savedHtmlOverflow = html.style.overflow;
  savedHtmlOverscroll = html.style.overscrollBehavior;
  savedBodyStyle = {
    overflow: body.style.overflow,
    touchAction: body.style.touchAction,
  };
  savedBodyOverscroll = body.style.overscrollBehavior;

  const progress = headerScrollProgress(savedScrollY);
  html.classList.add("starpay-scroll-locked");
  freezeHeaderProgress(progress);

  html.style.overflow = "hidden";
  html.style.overscrollBehavior = "none";
  body.style.overflow = "hidden";
  body.style.overscrollBehavior = "none";
  // Keep pan gestures for overlay sheets; background scroll is blocked by the guard.
  body.style.touchAction = "manipulation";

  attachTouchGuard();
}

export function unlockBodyScroll() {
  if (typeof document === "undefined") return;
  if (lockCount === 0) return;
  lockCount -= 1;
  if (lockCount > 0) return;

  const body = document.body;
  const html = document.documentElement;
  html.classList.remove("starpay-scroll-locked");
  html.style.overflow = savedHtmlOverflow;
  html.style.overscrollBehavior = savedHtmlOverscroll;
  html.style.removeProperty("--header-scroll-lock-progress");

  if (savedBodyStyle) {
    body.style.overflow = savedBodyStyle.overflow ?? "";
    body.style.touchAction = savedBodyStyle.touchAction ?? "";
  }
  body.style.overscrollBehavior = savedBodyOverscroll;
  savedBodyStyle = null;

  detachTouchGuard();

  // scrollY was never forced to 0 — only restore if something else moved it.
  const y = window.scrollY || window.pageYOffset || 0;
  if (Math.abs(y - savedScrollY) > 1) {
    window.scrollTo(0, savedScrollY);
  }
}

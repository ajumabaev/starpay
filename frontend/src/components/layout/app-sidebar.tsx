"use client";

import { Broadcast, Headset, X, type Icon } from "@phosphor-icons/react";
import { usePathname } from "next/navigation";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { LocalizedLink } from "@/components/ui/localized-link";
import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { cn } from "@/lib/cn";
import { APP_PRIMARY_NAV } from "@/lib/app-nav";
import {
  APP_SIDEBAR_ICON_WIDTH,
  APP_SIDEBAR_MAX_WIDTH,
  APP_DESKTOP_MQ,
  clampAppSidebarWidth,
  isAppSidebarIconMode,
} from "@/lib/app-sidebar";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { useProfileMenuItems } from "@/lib/hooks/use-profile-menu-items";
import { isShopProtectedPath } from "@/lib/shop-protected-paths";
import { openTelegramContactLink } from "@/lib/telegram-channel";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";
import { warmRouteData } from "@/lib/warm-app-data";

const SIDEBAR_FOOTER_ICONS: Record<string, Icon> = {
  community: Broadcast,
  support: Headset,
};

function sidebarNavItemClass(iconMode: boolean, active = false) {
  return cn(
    "group relative flex items-center rounded-full text-[13px] font-medium transition-colors duration-200",
    iconMode
      ? "aspect-square size-11 shrink-0 justify-center p-0"
      : "min-h-11 w-full justify-start gap-2.5 px-3 py-2.5 text-left",
    active
      ? "bg-nav-active text-foreground"
      : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
  );
}

type AppSidebarProps = {
  open: boolean;
  width: number;
  ready: boolean;
  onWidthChange: (width: number) => void;
  onCommitWidth: (width: number) => void;
  onClose: () => void;
};

export function AppSidebar({
  open,
  width,
  ready,
  onWidthChange,
  onCommitWidth,
  onClose,
}: AppSidebarProps) {
  const pathname = stripLocale(usePathname() || "/");
  const { locale, user } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  const t = dictionaries[locale];
  const guest = !user && !isTelegramMiniApp();
  const { linkItems } = useProfileMenuItems();
  const [isDesktop, setIsDesktop] = useState(false);
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  useLayoutEffect(() => {
    const mq = window.matchMedia(APP_DESKTOP_MQ);
    const sync = () => setIsDesktop(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const iconMode = ready && isDesktop && isAppSidebarIconMode(width);

  const onResizePointerDown = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      dragRef.current = { startX: event.clientX, startWidth: width };
      setDragging(true);
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    [width],
  );

  const onResizePointerMove = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (!dragRef.current) return;
      const delta = event.clientX - dragRef.current.startX;
      onWidthChange(clampAppSidebarWidth(dragRef.current.startWidth + delta));
    },
    [onWidthChange],
  );

  const endResize = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (!dragRef.current) return;
      const delta = event.clientX - dragRef.current.startX;
      const next = clampAppSidebarWidth(dragRef.current.startWidth + delta);
      dragRef.current = null;
      setDragging(false);
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      onCommitWidth(next);
    },
    [onCommitWidth],
  );

  const onResizeKeyDown = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      const step = event.shiftKey ? 24 : 8;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        onCommitWidth(width - step);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        onCommitWidth(width + step);
      } else if (event.key === "Home") {
        event.preventDefault();
        onCommitWidth(APP_SIDEBAR_ICON_WIDTH);
      } else if (event.key === "End") {
        event.preventDefault();
        onCommitWidth(APP_SIDEBAR_MAX_WIDTH);
      }
    },
    [onCommitWidth, width],
  );

  useEffect(() => {
    if (!dragging) return;
    const prevCursor = document.body.style.cursor;
    const prevSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    return () => {
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevSelect;
    };
  }, [dragging]);

  const navList = (
    <nav
      className={cn(
        "flex min-h-0 flex-1 flex-col overflow-y-auto py-2",
        iconMode ? "px-2" : "px-3",
      )}
      aria-label={t.appSidebarNavAria}
    >
      <ul className={cn("space-y-1", iconMode && "flex flex-col items-center")}>
        {APP_PRIMARY_NAV.map((item) => {
          const active = item.match(pathname);
          const labelKey = item.sidebarLabelKey ?? item.labelKey;
          const label = t[labelKey];
          const NavIcon = item.sidebarIcon ?? item.Icon;
          const className = sidebarNavItemClass(iconMode, active);

          const content = (
            <>
              {NavIcon ? (
                <NavIcon size={22} weight={active ? "fill" : "regular"} aria-hidden className="shrink-0" />
              ) : null}
              <span
                className={cn(
                  "min-w-0 flex-1 truncate text-left",
                  iconMode && "sr-only",
                )}
              >
                {label}
              </span>
            </>
          );

          return (
            <li key={item.id} className={cn(iconMode ? "flex justify-center" : "w-full")}>
              {guest && isShopProtectedPath(item.href) ? (
                // Signed-out visitors keep the same item, but as a button — no URL to open or share.
                <button
                  type="button"
                  title={iconMode ? label : undefined}
                  className={className}
                  onClick={() => openSignIn({ blocking: true })}
                >
                  {content}
                </button>
              ) : (
                <LocalizedLink
                  href={item.href}
                  prefetch
                  title={iconMode ? label : undefined}
                  onPointerEnter={() => warmRouteData(item.href, { locale, userId: user?.id })}
                  onFocus={() => warmRouteData(item.href, { locale, userId: user?.id })}
                  onClick={() => {
                    if (typeof window !== "undefined" && window.matchMedia("(max-width: 1023px)").matches) {
                      onClose();
                    }
                  }}
                  className={className}
                  aria-current={active ? "page" : undefined}
                >
                  {content}
                </LocalizedLink>
              )}
            </li>
          );
        })}
      </ul>
      {isDesktop && linkItems.length > 0 ? (
        <ul
          className={cn("mt-auto space-y-1", iconMode && "flex flex-col items-center")}
          aria-label={t.appSidebarFooterAria}
        >
          {linkItems.map((item) => {
            const label = item.label;
            const FooterIcon = SIDEBAR_FOOTER_ICONS[item.id];
            const className = sidebarNavItemClass(iconMode, false);
            const content = (
              <>
                {FooterIcon ? (
                  <FooterIcon size={22} weight="regular" aria-hidden className="shrink-0" />
                ) : null}
                <span
                className={cn(
                  "min-w-0 flex-1 truncate text-left",
                  iconMode && "sr-only",
                )}
              >
                {label}
              </span>
              </>
            );

            if (item.external && item.href) {
              return (
                <li key={item.id} className={cn(iconMode ? "flex justify-center" : "w-full")}>
                  <button
                    type="button"
                    title={iconMode ? label : undefined}
                    className={className}
                    onClick={() => openTelegramContactLink(item.href!)}
                  >
                    {content}
                  </button>
                </li>
              );
            }

            if (!item.href) return null;

            return (
              <li key={item.id} className={cn(iconMode ? "flex justify-center" : "w-full")}>
                <LocalizedLink
                  href={item.href}
                  prefetch
                  title={iconMode ? label : undefined}
                  className={className}
                >
                  {content}
                </LocalizedLink>
              </li>
            );
          })}
        </ul>
      ) : null}
    </nav>
  );

  return (
    <>
      <div
        className={cn(
          "fixed inset-0 z-40 bg-black/50 transition-opacity duration-200 lg:hidden",
          open ? "opacity-100" : "pointer-events-none opacity-0",
        )}
        onClick={onClose}
        aria-hidden={!open}
      />
      <aside
        id="starpay-app-sidebar"
        suppressHydrationWarning
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex w-[min(100%,15rem)] flex-col border-r border-border-subtle bg-header lg:w-[var(--sidebar-width)]",
          ready && !dragging && "transition-[transform,width] duration-200 ease-out",
          open ? "translate-x-0" : "-translate-x-full lg:translate-x-0",
        )}
        style={
          {
            "--sidebar-width": ready ? `${width}px` : `${APP_SIDEBAR_ICON_WIDTH}px`,
          } as CSSProperties
        }
        data-icon-mode={iconMode ? "true" : undefined}
      >
        <div
          className={cn(
            "flex items-center gap-2 py-4",
            iconMode ? "justify-center px-2" : "justify-between px-4",
          )}
        >
          <LocalizedLink
            href="/shop"
            prefetch
            className={cn(
              "flex min-w-0 items-center gap-2 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring",
              iconMode && "justify-center",
            )}
            onClick={() => {
              if (typeof window !== "undefined" && window.matchMedia("(max-width: 1023px)").matches) {
                onClose();
              }
            }}
          >
            <StarPayLogo className="h-9 w-9 shrink-0" />
            {!iconMode ? (
              <span className="truncate text-base font-semibold tracking-tight text-foreground">StarPay</span>
            ) : null}
          </LocalizedLink>
          <button
            type="button"
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground lg:hidden"
            onClick={onClose}
            aria-label={t.appSidebarClose}
          >
            <X size={22} weight="bold" aria-hidden />
          </button>
        </div>
        {navList}
        {ready && open ? (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label={t.appSidebarResize}
            aria-valuemin={APP_SIDEBAR_ICON_WIDTH}
            aria-valuemax={APP_SIDEBAR_MAX_WIDTH}
            aria-valuenow={width}
            tabIndex={0}
            className={cn(
              "absolute inset-y-0 right-0 z-10 hidden w-2 translate-x-1/2 cursor-col-resize touch-none lg:block",
              "after:absolute after:inset-y-0 after:left-1/2 after:w-px after:-translate-x-1/2 after:bg-transparent after:transition-colors",
              "hover:after:bg-primary/60 focus-visible:outline-none focus-visible:after:bg-primary",
              dragging && "after:bg-primary",
            )}
            onPointerDown={onResizePointerDown}
            onPointerMove={onResizePointerMove}
            onPointerUp={endResize}
            onPointerCancel={endResize}
            onKeyDown={onResizeKeyDown}
          />
        ) : null}
      </aside>
    </>
  );
}
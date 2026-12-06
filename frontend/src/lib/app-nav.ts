import type { Icon } from "@phosphor-icons/react";
import { Coins, Gift, House, Package, Trophy } from "@phosphor-icons/react";

export const ORDERS_LIST_PATHS = new Set([
  "/orders",
  "/orders/all",
  "/orders/completed",
  "/orders/cancelled",
]);

export type AppNavItem = {
  id: string;
  href: string;
  labelKey: "navHome" | "navMain" | "navGifts" | "navOrders" | "navRating" | "navTasks";
  match: (path: string) => boolean;
  Icon: Icon | null;
  /** Bottom nav — StarPay mark on home tab. */
  brand?: boolean;
  /** Desktop sidebar — overrides label/icon for home. */
  sidebarLabelKey?: "navMain";
  sidebarIcon?: Icon;
};

export const APP_PRIMARY_NAV: AppNavItem[] = [
  {
    id: "home",
    href: "/shop",
    labelKey: "navHome",
    match: (p) => p === "/shop",
    Icon: null,
    brand: true,
    sidebarLabelKey: "navMain",
    sidebarIcon: House,
  },
  {
    id: "gifts",
    href: "/gifts",
    labelKey: "navGifts",
    match: (p) =>
      p === "/gifts" ||
      p.startsWith("/gifts/") ||
      p === "/nfts" ||
      p.startsWith("/nfts/"),
    Icon: Gift,
  },
  {
    id: "orders",
    href: "/orders/all",
    labelKey: "navOrders",
    match: (p) => ORDERS_LIST_PATHS.has(p),
    Icon: Package,
  },
  {
    id: "rating",
    href: "/rating",
    labelKey: "navRating",
    match: (p) => p === "/rating",
    Icon: Trophy,
  },
  {
    id: "tasks",
    href: "/tasks/special",
    labelKey: "navTasks",
    match: (p) => p === "/tasks" || p.startsWith("/tasks/"),
    Icon: Coins,
  },
];

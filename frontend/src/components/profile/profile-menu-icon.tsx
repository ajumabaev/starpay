import {
  Broadcast,
  Crown,
  Cube,
  DownloadSimple,
  GearSix,
  Headset,
  Package,
  Ticket,
  UsersThree,
} from "@phosphor-icons/react";

export function ProfileMenuIcon({ id, size = 16 }: { id: string; size?: number }) {
  const className = "shrink-0";
  if (id === "referrals") {
    return <UsersThree className={className} size={size} weight="regular" aria-hidden />;
  }
  if (id === "settings") return <GearSix className={className} size={size} weight="regular" aria-hidden />;
  if (id === "support") return <Headset className={className} size={size} weight="regular" aria-hidden />;
  if (id === "community") {
    return <Broadcast className={className} size={size} weight="regular" aria-hidden />;
  }
  if (id === "orders") return <Package className={className} size={size} weight="regular" aria-hidden />;
  if (id === "inventory") return <Cube className={className} size={size} weight="duotone" aria-hidden />;
  if (id === "subscribe" || id === "subscription") {
    return <Crown className={className} size={size} weight="regular" aria-hidden />;
  }
  if (id === "promocode") {
    return <Ticket className={className} size={size} weight="regular" aria-hidden />;
  }
  if (id === "install") {
    return <DownloadSimple className={className} size={size} weight="regular" aria-hidden />;
  }
  return null;
}
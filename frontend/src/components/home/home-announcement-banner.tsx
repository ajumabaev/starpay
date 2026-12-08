"use client";

import { CaretRight } from "@phosphor-icons/react";
import Image from "next/image";

import { cn } from "@/lib/cn";

/** Shop announcement creative, 1200×600 (2:1). */
const ANNOUNCEMENT_IMAGE = "/images/shop/announcement.jpg";
const ANNOUNCEMENT_HREF = "https://t.me/bitz_exchange_bot";
const ANNOUNCEMENT_CTA = "Перейти";
/** Column is the page width on phones and 800px in the desktop shell (832 minus padding). */
const ANNOUNCEMENT_SIZES = "(min-width: 1024px) 800px, calc(100vw - 24px)";

const frameClass = cn(
  "block overflow-hidden rounded-[14px] bg-surface",
  "transition-opacity duration-200 ease-out hover:opacity-90 active:scale-[0.98]",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);

function AnnouncementImage({ cta }: { cta: string }) {
  return (
    <span className="relative block aspect-[1200/600] w-full">
      <Image
        src={ANNOUNCEMENT_IMAGE}
        alt=""
        fill
        sizes={ANNOUNCEMENT_SIZES}
        quality={90}
        className="object-cover"
        draggable={false}
      />
      <span className="absolute bottom-3 left-3 inline-flex h-10 items-center gap-1 rounded-full bg-primary px-3.5 text-xs font-semibold text-primary-foreground sm:bottom-4 sm:left-4">
        {cta}
        <CaretRight size={16} weight="bold" aria-hidden />
      </span>
    </span>
  );
}

export function HomeAnnouncementBanner() {
  return (
    <a
      href={ANNOUNCEMENT_HREF}
      target="_blank"
      rel="noopener noreferrer"
      className={frameClass}
    >
      <AnnouncementImage cta={ANNOUNCEMENT_CTA} />
    </a>
  );
}

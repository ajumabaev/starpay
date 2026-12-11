"use client";

import { Ticket } from "@phosphor-icons/react";

import { dictionaries, type Locale } from "@/lib/i18n";
import { showToast } from "@/lib/toast-store";

export function showGiveawayEnterToast(
  locale: Locale,
  opts: { tickets: number; idempotent?: boolean },
) {
  const t = dictionaries[locale];
  const count = Math.max(0, Math.floor(Number(opts.tickets) || 0));

  if (opts.idempotent) {
    const message = t.giveawaysEnterToastIdempotent;
    if (!message) return;
    showToast(message, "success", 3200, `giveaway-enter:idempotent:${count}`, false);
    return;
  }

  const template = t.giveawaysEnterToastSuccess;
  if (!template) return;
  const message = template.replaceAll("{count}", String(count));

  showToast(message, "success", 3600, `giveaway-enter:${count}:${Date.now()}`, false, (
    <span className="inline-flex items-center gap-1.5">
      <Ticket size={16} weight="fill" className="shrink-0 text-emerald-500" aria-hidden />
      {message}
    </span>
  ));
}
import { apiFetch } from "@/lib/api";

/** Background GIFTS/NFT privacy warm when a gift detail page opens (non-blocking). */
export function warmGiftRecipientValidate(opts: {
  giftId?: string | null;
  giftKind?: "unlimited" | "unique" | "limited";
}): void {
  const giftKind = opts.giftKind || "unlimited";
  const giftId = (opts.giftId || "").trim();
  if (!giftId && giftKind === "unlimited") return;
  void apiFetch<{ ok?: boolean }>("/recipients/warm-gift", {
    method: "POST",
    body: JSON.stringify({ gift_id: giftId, gift_kind: giftKind }),
  }).catch(() => undefined);
}
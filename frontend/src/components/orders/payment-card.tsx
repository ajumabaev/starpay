function maskCardNumber(number: string, last4?: string): string {
  const digits = number.replace(/\s|-/g, "");
  const tail = (last4 || digits.slice(-4)).replace(/\D/g, "").slice(-4);
  if (tail.length < 4) return "•••• •••• •••• ••••";
  return `•••• •••• •••• ${tail}`;
}

export function PaymentCard({
  number,
  holderName,
  last4,
}: {
  /** Full PAN — kept for callers; display is always masked. */
  number: string;
  holderName: string;
  last4?: string;
}) {
  return (
    <div
      className="w-full overflow-hidden rounded-[16px]"
      style={{
        background: "linear-gradient(145deg, #121840 0%, #1c2560 45%, #0e101b 100%)",
        boxShadow: "0 16px 40px rgba(0, 0, 0, 0.45)",
      }}
    >
      <div
        className="relative flex aspect-[374/148] w-full flex-col justify-between"
        style={{
          background:
            "radial-gradient(80% 70% at 90% 10%, color-mix(in srgb, var(--primary) 40%, transparent) 0%, transparent 60%), linear-gradient(135deg, #1c2560 0%, #283687 50%, #121840 100%)",
        }}
      >
        <div className="relative z-10 flex justify-end px-5 pt-5">
          <span className="text-sm font-semibold tracking-wide text-white/90">HUMO / UZCARD</span>
        </div>
        <div className="relative z-10 px-5 pb-5">
          <span
            className="font-mono text-2xl font-bold leading-none tracking-widest text-white"
            style={{ textShadow: "0 2px 12px rgba(0,0,0,0.45)" }}
          >
            {maskCardNumber(number, last4)}
          </span>
        </div>
      </div>

      <div className="h-px w-full bg-white/10" />

      <div
        className="flex aspect-[374/88] w-full items-center px-5"
        style={{
          background: "linear-gradient(180deg, #0e3348 0%, #0a2436 100%)",
        }}
      >
        <span className="text-lg font-semibold tracking-wide text-white">{holderName}</span>
      </div>
    </div>
  );
}

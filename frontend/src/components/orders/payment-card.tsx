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
        background: "var(--payment-card-shell)",
        boxShadow: "var(--payment-card-shadow)",
      }}
    >
      <div
        className="relative flex aspect-[374/148] w-full flex-col justify-between"
        style={{ background: "var(--payment-card-face)" }}
      >
        <div className="relative z-10 flex justify-end px-5 pt-5">
          <span
            className="text-sm font-semibold tracking-wide"
            style={{ color: "var(--payment-card-ink-muted)" }}
          >
            HUMO / UZCARD
          </span>
        </div>
        <div className="relative z-10 px-5 pb-5">
          <span
            className="font-mono text-2xl font-bold leading-none tracking-widest"
            style={{
              color: "var(--payment-card-ink)",
              textShadow: "var(--payment-card-pan-shadow)",
            }}
          >
            {maskCardNumber(number, last4)}
          </span>
        </div>
      </div>

      <div
        className="h-px w-full"
        style={{ backgroundColor: "var(--payment-card-divider)" }}
      />

      <div
        className="flex aspect-[374/88] w-full items-center px-5"
        style={{ background: "var(--payment-card-footer)" }}
      >
        <span
          className="text-lg font-semibold tracking-wide"
          style={{ color: "var(--payment-card-ink)" }}
        >
          {holderName}
        </span>
      </div>
    </div>
  );
}
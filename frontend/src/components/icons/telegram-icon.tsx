/** Telegram paper-plane (filled) — plane only, without circular badge. */
export function TelegramIcon({
  className,
  color = "currentColor",
}: {
  className?: string;
  color?: string;
}) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden
    >
      <path
        d="M9.417 15.181l-.397 5.584c.568 0 .814-.244 1.109-.537l2.663-2.545 5.518 4.037c1.012.558 1.73.264 1.982-.936l3.605-16.925h.001c.319-1.479-.537-2.058-1.52-1.712L1.114 9.66c-1.479.568-.145 1.395.501 1.73l5.835 2.787L19.61 5.77c.747-.472 1.427-.212 1.867.348"
        fill={color}
      />
    </svg>
  );
}
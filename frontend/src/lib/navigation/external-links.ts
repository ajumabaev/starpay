export function normalizeExternalUrl(url: string | null | undefined): string | null {
  const trimmed = url?.trim();
  return trimmed ? trimmed : null;
}

type ExternalNavItem = {
  id: string;
  href?: string;
  external?: boolean;
};

export function applyExternalLink<T extends ExternalNavItem>(
  item: T,
  url: string | null,
): T | null {
  if (!url) return null;
  return { ...item, href: url, external: true };
}

export function applyExternalLinks<T extends ExternalNavItem>(
  items: T[],
  urls: Record<string, string | null>,
): T[] {
  return items
    .map((item) => applyExternalLink(item, urls[item.id] ?? null))
    .filter((item): item is T => item !== null);
}

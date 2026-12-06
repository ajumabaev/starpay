import { redirect } from "next/navigation";

import { isLocale } from "@/lib/i18n/locale";

export default async function InventoryPage({
  params,
}: {
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  const locale = isLocale(lang) ? lang : "en";
  redirect(`/${locale}/inventory/gifts`);
}

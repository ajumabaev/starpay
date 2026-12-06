import { redirect } from "next/navigation";

import { isLocale } from "@/lib/i18n/locale";

/** Legacy tab route → unified tasks page. */
export default async function TasksReferralsRedirect({
  params,
}: {
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  const locale = isLocale(lang) ? lang : "en";
  redirect(`/${locale}/tasks`);
}

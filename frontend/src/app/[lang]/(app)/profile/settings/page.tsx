"use client";

import { useState, type ReactNode } from "react";
import { CaretRight, CurrencyDollar, Moon, Translate } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { ProfileCurrencyList } from "@/components/profile/profile-currency-list";
import { ProfileLanguageList } from "@/components/profile/profile-language-list";
import { ProfileThemeList } from "@/components/profile/profile-theme-list";
import { ActionSheet } from "@/components/ui/action-sheet";
import { cn } from "@/lib/cn";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useAppLanguage } from "@/lib/hooks/use-app-language";
import { useAppTheme } from "@/lib/hooks/use-app-theme";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { dictionaries } from "@/lib/i18n";
import { getLanguageLabel } from "@/lib/i18n/locale";

type SheetId = "theme" | "language" | "currency" | null;

function SettingsPickerRow({
  label,
  trailing,
  icon,
  onClick,
}: {
  label: string;
  trailing: string;
  icon: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-[72px] w-full items-center gap-3 px-4 text-sm font-medium text-foreground",
        "hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
      )}
    >
      <span
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
        aria-hidden
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1 truncate text-left">{label}</span>
      <span className="shrink-0 text-sm text-muted-foreground">{trailing}</span>
      <CaretRight size={16} weight="bold" className="shrink-0 text-muted-foreground" aria-hidden />
    </button>
  );
}

export default function ProfileSettingsPage() {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const { currencyId } = useAppCurrency();
  const { languageId } = useAppLanguage();
  const { themeLabel } = useAppTheme();
  const [sheet, setSheet] = useState<SheetId>(null);

  useSheetOnboarding("profile-settings-theme", sheet === "theme");
  useSheetOnboarding("profile-settings-language", sheet === "language");
  useSheetOnboarding("profile-settings-currency", sheet === "currency");

  return (
    <PageContainer className="flex flex-col gap-2">
      <div className="grid grid-cols-1 gap-2 lg:grid-cols-2 lg:items-start lg:gap-3">
        <div className="h-fit divide-y divide-border-subtle overflow-hidden rounded-[16px] bg-surface">
          <SettingsPickerRow
            label={t.profileTheme}
            trailing={themeLabel}
            icon={<Moon className="h-[22px] w-[22px]" weight="regular" />}
            onClick={() => setSheet("theme")}
          />
          <SettingsPickerRow
            label={t.profileLanguage}
            trailing={getLanguageLabel(languageId)}
            icon={<Translate className="h-[22px] w-[22px]" weight="regular" />}
            onClick={() => setSheet("language")}
          />
        </div>
        <div className="h-fit divide-y divide-border-subtle overflow-hidden rounded-[16px] bg-surface">
          <SettingsPickerRow
            label={t.profileCurrency}
            trailing={currencyId}
            icon={<CurrencyDollar className="h-[22px] w-[22px]" weight="regular" />}
            onClick={() => setSheet("currency")}
          />
        </div>
      </div>

      <ActionSheet open={sheet === "theme"} onClose={() => setSheet(null)} title={t.profileTheme}>
        <div data-onboard="profile-settings-theme">
          <ProfileThemeList variant="sheet" onSelected={() => setSheet(null)} />
        </div>
      </ActionSheet>

      <ActionSheet
        open={sheet === "language"}
        onClose={() => setSheet(null)}
        title={t.profileLanguage}
      >
        <div data-onboard="profile-settings-language">
          <ProfileLanguageList variant="sheet" onSelected={() => setSheet(null)} />
        </div>
      </ActionSheet>

      <ActionSheet
        open={sheet === "currency"}
        onClose={() => setSheet(null)}
        title={t.profileCurrency}
      >
        <div data-onboard="profile-settings-currency">
          <ProfileCurrencyList variant="sheet" onSelected={() => setSheet(null)} />
        </div>
      </ActionSheet>
    </PageContainer>
  );
}

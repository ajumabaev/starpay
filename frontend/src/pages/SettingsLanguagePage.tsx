import { AppLayout } from "@/components/layout/AppLayout";
import { Header } from "@/components/layout/Header";
import { useTranslation } from "react-i18next";
import { Check } from "lucide-react";
import { useState } from "react";
import apiClient from "@/lib/apiClient";
import { showToast } from "@/store/toastStore";

function ButtonItem({
  label,
  isSelected,
  onClick,
  disabled,
}: {
  label: string;
  isSelected: boolean;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex px-[21px] py-3.5 gap-[25px] justify-betweeen items-center disabled:opacity-50"
    >
      <span
        className={
          `flex justify-left items-center flex-1 text-sm font-medium` +
          (isSelected ? " text-accent" : " text-white")
        }
      >
        {label}
      </span>

      <div className="ml-2 flex justify-end items-center">
        {isSelected && (
          <Check className="h-5 w-5 text-accent" aria-hidden="true" />
        )}
      </div>
    </button>
  );
}

export function SettingsLanguagePage() {
  const { t, i18n } = useTranslation();
  const [isUpdating, setIsUpdating] = useState(false);

  const currentLanguage = i18n.language;

  const languages = [
    {
      label: t("pages.settings.language.list.uz.label"),
      code: "uz",
    },
    {
      label: t("pages.settings.language.list.ru.label"),
      code: "ru",
    },
    {
      label: t("pages.settings.language.list.en.label"),
      code: "en",
    },
  ];

  const handleLanguageChange = async (langCode: string) => {
    if (langCode === currentLanguage || isUpdating) return;

    setIsUpdating(true);
    try {
      const res = await apiClient.post("/api/v1/users/me/language/", {
        language: langCode,
      });
      if (res.data.success) {
        await i18n.changeLanguage(langCode);
      } else {
        showToast(res.data.error || "Failed to update language", "error");
      }
    } catch (e: any) {
      const errorMsg = e.response?.data?.error || "Server error";
      showToast(errorMsg, "error");
    } finally {
      setIsUpdating(false);
    }
  };

  return (
    <AppLayout hideNav={true}>
      <Header title={t("pages.settings.language.title")} backUrl="/profile" />

      <main className="pb-24">
        <div className="py-3.5 flex flex-col">
          <div className="flex flex-col bg-secondary py-1 -mx-3.5">
            {languages.map((lang) => (
              <ButtonItem
                key={lang.code}
                label={lang.label}
                isSelected={currentLanguage === lang.code}
                onClick={() => handleLanguageChange(lang.code)}
                disabled={isUpdating}
              />
            ))}
          </div>
        </div>
      </main>
    </AppLayout>
  );
}

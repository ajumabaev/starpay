import { useState } from "react";
import { Link } from "react-router-dom";
import { AppLayout } from "@/components/layout/AppLayout";
import {
  ShoppingBag,
  ChevronRight,
  Info,
  MessageCircleQuestionMark,
  Languages,
  CircleUser,
} from "lucide-react";
import { useTranslation } from "react-i18next";

function ButtonItem({
  icon: Icon,
  label,
  href,
}: {
  icon: React.ElementType;
  label: string;
  href: string;
}) {
  return (
    <Link
      to={href}
      className="flex px-[21px] py-3.5 gap-[25px] justify-betweeen items-center"
    >
      <div className="flex justify-center bg-accent items-center rounded-full p-[7px]">
        <Icon className="text-black" />
      </div>

      <span className="flex justify-left items-center flex-1 text-sm font-medium text-white">
        {label}
      </span>

      <div className="ml-2 flex justify-end items-center">
        <ChevronRight className="h-5 w-5 text-gray-400" aria-hidden="true" />
      </div>
    </Link>
  );
}

export function ProfilePage() {
  const { t } = useTranslation();
  const [imgError, setImgError] = useState(false);

  const tg = (window as any).Telegram?.WebApp;
  const user = tg?.initDataUnsafe?.user;

  const firstName = user?.first_name || "";
  const photoUrl = user?.photo_url;

  const sections = {
    1: [
      {
        label: t("pages.orders.tabName"),
        icon: ShoppingBag,
        href: "/orders",
      },
    ],
    2: [
      {
        label: t("pages.settings.language.title"),
        icon: Languages,
        href: "/settings/language",
      },
    ],
    3: [
      {
        label: t("pages.faq.title"),
        icon: MessageCircleQuestionMark,
        href: "/faq",
      },
      {
        label: t("pages.support.title"),
        icon: Info,
        href: "https://t.me/asadbek09_08",
      },
    ],
  };

  return (
    <AppLayout>
      <main className="pb-24">
        <div className="space-y-9 py-3.5 flex flex-col">
          <section className="flex flex-col justify-center items-center gap-3">
            {photoUrl && !imgError ? (
              <div className="w-[120px] h-[120px] border border-secondary rounded-full">
                <img
                  src={photoUrl}
                  alt="User avatar"
                  className="w-full h-full bg-on-secondary rounded-full object-cover"
                  onError={() => setImgError(true)}
                />
              </div>
            ) : (
              <CircleUser
                className="w-16 h-16 text-on-secondary"
                strokeWidth={1.5}
              />
            )}

            <h1 className="text-[20px] font-medium text-white">{firstName}</h1>
          </section>

          <section className="space-y-2.5 flex flex-col">
            {Object.values(sections).map((section, index) => (
              <div
                key={index}
                className="flex flex-col bg-secondary py-1 -mx-3.5"
              >
                {section.map((item, itemIndex) => (
                  <ButtonItem
                    key={itemIndex}
                    icon={item.icon}
                    label={item.label}
                    href={item.href}
                  />
                ))}
              </div>
            ))}
          </section>
        </div>
      </main>
    </AppLayout>
  );
}

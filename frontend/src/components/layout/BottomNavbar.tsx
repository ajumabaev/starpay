import { useState } from 'react';
import { Home, UserRound, Gift } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

interface BottomNavbarButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode;
}

/**
 * Reusable styled button for BottomNavbar.
 */
export function BottomNavbar({ children, ...props }: BottomNavbarButtonProps) {
  return (
    <div className='sub-navbar flex justify-center items-center py-3 gap-2'>
      <button
        type="button"
        {...props}
        className={
          'w-full h-12 bg-accent text-black p-3 rounded-full font-medium text-sm disabled:opacity-60 disabled:cursor-not-allowed transition-opacity' +
          (props.className || '')
        }
      >
        {children}
      </button>
    </div>
  );
}

export function BottomMainNavbar() {
  const location = useLocation();
  const { t } = useTranslation();

  const [imgError, setImgError] = useState(false);

  const tg = (window as any).Telegram?.WebApp;
  const user = tg?.initDataUnsafe?.user;

  const firstName = user?.first_name || "";
  const photoUrl = user?.photo_url;

  const links = [
    { icon: Home, label: t("pages.home.title"), href: '/stars' },
    { icon: Gift, label: t("pages.referral.title"), href: '/referral' },
    { icon: UserRound, photoUrl: photoUrl, label: firstName, href: '/profile' },
  ];

  return (
    <div className='flex justify-center h-[62px] -mx-3.5'>
      {links.map((link) => {
        const isActive = location.pathname === link.href;

        return (
          <Link
            key={link.href}
            to={link.href}
            className={`flex-1 flex flex-col items-center justify-center gap-1 ${isActive ? 'text-white' : 'text-gray-400'}`}>

            {link.photoUrl && !imgError ? (
              <div className="w-7 h-7 border border-secondary rounded-full">
                <img
                  src={link.photoUrl}
                  alt="User avatar"
                  className="w-full h-full bg-on-secondary rounded-full object-cover"
                  onError={() => setImgError(true)}
                />
              </div>
            ) : (
              <link.icon className='w-6 h-6' strokeWidth='1.75' />
            )}

            <span className='text-[10.5px] font-medium'>
              {link.label}
            </span>
          </Link>
        )
      })}
    </div>
  )
}
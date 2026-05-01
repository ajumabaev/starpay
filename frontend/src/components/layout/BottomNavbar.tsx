import type { ButtonHTMLAttributes, ReactNode } from 'react';

interface BottomNavbarButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode;
}

/**
 * Reusable styled button for BottomNavbar.
 */
export function BottomNavbar({ children, ...props }: BottomNavbarButtonProps) {
  return (
    <div className='sub-navbar flex justify-center items-center py-3 px-3.5 bg-primary gap-2'>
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

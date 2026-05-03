import type { ReactNode } from 'react';

import { BottomMainNavbar } from './BottomNavbar';

interface AppLayoutProps {
    children: ReactNode;
    subNav?: ReactNode;
    hideNav?: boolean;
}

/**
 * Main app shell: max-width 480px mobile frame, header at top, main content, sticky bottom sub-nav.
 */
export function AppLayout({ children, subNav, hideNav }: AppLayoutProps) {
    return (
        <div className="app">
            {children}
            <div className="fixed bottom-0 flex flex-col z-50 w-full max-w-[480px] left-0 right-0 mx-auto bg-primary px-3.5">
                
                { subNav }

                {!hideNav && <BottomMainNavbar />}
            
            </div>
        </div>
    );
}

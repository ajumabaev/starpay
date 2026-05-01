import type { ReactNode } from 'react';

interface AppLayoutProps {
    children: ReactNode;
    subNav?: ReactNode;
}

/**
 * Main app shell: max-width 480px mobile frame, header at top, main content, sticky bottom sub-nav.
 */
export function AppLayout({ children, subNav }: AppLayoutProps) {
    return (
        <div className="app">
            {children}
            {subNav && (
                <div className="fixed bottom-0 flex flex-col z-50 w-full max-w-[480px] left-0 right-0 mx-auto">
                    {subNav}
                </div>
            )}
        </div>
    );
}

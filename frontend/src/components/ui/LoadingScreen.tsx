import { Lock } from 'lucide-react';
import { useTranslation } from 'react-i18next';

export interface LoadingScreenProps {
    title?: string;
    message?: string;
    showSpinner?: boolean;
}

/**
 * Universal full-screen loading screen overlay.
 * Handles app initialization, auth shim, and maintenance states.
 */
export function LoadingScreen({
    title,
    message,
    showSpinner = true,
}: LoadingScreenProps) {
    // Note: message prop takes precedence over i18n default
    const { t } = useTranslation();
    const displayMessage = message ?? t('loading.default');
    return (
        <div className="fixed inset-0 z-[10000] flex flex-col items-center justify-center gap-6 bg-black px-6">
            {showSpinner ? (
                <div className="relative w-16 h-16">
                    <div className="absolute inset-0 rounded-full border-4 border-[#FFFFFF1A]" />
                    <div className="absolute inset-0 rounded-full border-4 border-t-accent border-r-transparent border-b-transparent border-l-transparent animate-spin" />
                </div>
            ) : (
                <div className="w-16 h-16 flex items-center justify-center rounded-full bg-[#FFFFFF1A]">
                    <Lock className="w-8 h-8 text-gray-400" />
                </div>
            )}

            <div className="flex flex-col items-center gap-2 text-center max-w-xs">
                {title && <span className="text-white text-base font-semibold">{title}</span>}
                <span className="text-[#FFFFFF99] text-sm">{displayMessage}</span>
            </div>
        </div>
    );
}

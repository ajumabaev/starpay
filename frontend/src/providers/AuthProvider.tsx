import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import apiClient from '@/lib/apiClient';
import { LoadingScreen } from '@/components/ui/LoadingScreen';
import { useServiceHealth } from '@/hooks/useServiceHealth';

export interface AuthUser {
    id: number;
    username: string;
}

interface AuthContextValue {
    user: AuthUser | null;
    isLoading: boolean;
    telegramState: 'ready' | 'shim' | 'denied';
}

const AuthContext = createContext<AuthContextValue>({
    user: null,
    isLoading: true,
    telegramState: 'shim',
});

export function useAuth() {
    return useContext(AuthContext);
}

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

async function tryTelegramLogin(initData: string): Promise<boolean> {
    try {
        // Tokens are set as httpOnly cookies by the backend
        const res = await apiClient.post<{ success: boolean; error?: string }>('/api/v1/users/tg-login/', {
            initData,
        });
        return res.data.success;
    } catch {
        return false;
    }
}

async function fetchCurrentUser(): Promise<AuthUser | null> {
    try {
        const res = await apiClient.get<AuthUser>('/api/v1/users/me/');
        return res.data;
    } catch {
        return null;
    }
}

interface AuthProviderProps {
    children: ReactNode;
}

/**
 * Client-facing auth flow:
 * 1. Mock mode (VITE_USE_MOCK=true) → skip auth, go straight to app
 * 2. Already authenticated (valid JWT) → go straight to app
 * 3. Inside Telegram WebApp (has initData) → POST to /users/tg-login/
 * 4. Anything else → show "Access Restricted" (must open via Telegram bot)
 */
export function AuthProvider({ children }: AuthProviderProps) {
    const { t } = useTranslation();
    const [user, setUser] = useState<AuthUser | null>(null);
    const [isLoading, setIsLoading] = useState(true);
    const [telegramState, setTelegramState] = useState<AuthContextValue['telegramState']>('shim');

    // Only check backend health if we're inside Telegram (have initData) and not mocking
    const tg = (window as any).Telegram?.WebApp;
    const hasTelegram = USE_MOCK || !!tg?.initData;
    const { isHealthy, isChecking } = useServiceHealth(hasTelegram && !USE_MOCK);

    useEffect(() => {
        let cancelled = false;
        let isInitializing = true;

        async function restrict() {
            if (!cancelled) {
                setTelegramState('denied');
                setIsLoading(false);
            }
        }

        async function init() {
            const startTime = Date.now();

            // Helper to ensure at least 500ms loading time
            const finish = async (fn: () => void) => {
                const elapsed = Date.now() - startTime;
                const remaining = Math.max(0, 500 - elapsed);
                if (remaining > 0) await new Promise(r => setTimeout(r, remaining));
                if (!cancelled) fn();
            };

            // Dev mock mode — bypass auth entirely
            if (USE_MOCK) {
                await finish(() => {
                    setUser({ id: 1, username: 'mock_user' });
                    setTelegramState('ready');
                    setIsLoading(false);
                });
                return;
            }

            // 1. Must be inside Telegram WebApp
            const tg = (window as any).Telegram?.WebApp;
            if (!tg?.initData) {
                await finish(() => restrict());
                return;
            }

            // Initialize TG WebApp properties
            try {
                tg.expand();
                tg.setBackgroundColor('#080808');
                tg.setHeaderColor('#080808');
            } catch (err) {
                console.warn('Failed to initialize Telegram WebApp properties:', err);
            }

            // 2. Wait for backend health
            if (isChecking) return;
            if (!isHealthy) {
                setTelegramState('shim');
                setIsLoading(false);
                return;
            }

            // 3. Try existing session (cookie-based auth)
            {
                let existingUser = await fetchCurrentUser();
                const tgUser = tg.initDataUnsafe?.user;

                console.log('Session identity check:', {
                    existingUser: existingUser?.username,
                    tgUser: tgUser?.id,
                    initDataPresent: !!tg.initData
                });

                // CRITICAL: Verify that the current session belongs to the current Telegram user.
                // This prevents "session bleeding" when switching accounts on mobile.
                const isCorrectUser = existingUser && tgUser && String(existingUser.username) === String(tgUser.id);

                if (isCorrectUser && (existingUser as any).is_active !== false) {
                    console.log('Session identity verified.');
                    await finish(() => {
                        setUser(existingUser);
                        setTelegramState('ready');
                        setIsLoading(false);
                    });
                    return;
                }

                if (existingUser && !isCorrectUser) {
                    console.warn('Session identity mismatch detected! Forcing re-login.');
                }
            }

            // 4. Fallback to Telegram login if no valid session
            const ok = await tryTelegramLogin(tg.initData);
            if (ok) {
                let freshUser = await fetchCurrentUser();
                if (!freshUser || (freshUser as any).is_active === false) {
                    await finish(() => restrict());
                    return;
                }
                await finish(() => {
                    setUser(freshUser);
                    setTelegramState('ready');
                    setIsLoading(false);
                });
            } else {
                await finish(() => restrict());
            }

            isInitializing = false;
        }

        init();

        const handleAuthExpired = () => {
            if (!isInitializing) {
                restrict();
            }
        };
        window.addEventListener('auth-expired', handleAuthExpired);

        return () => {
            cancelled = true;
            window.removeEventListener('auth-expired', handleAuthExpired);
        };
    }, [isHealthy, isChecking]);

    useEffect(() => {
        const isShowingOverlay = isChecking || (isLoading && telegramState === 'shim') || !isHealthy || telegramState === 'denied';
        if (isShowingOverlay) {
            document.body.classList.add('overflow-hidden');
        } else {
            document.body.classList.remove('overflow-hidden');
        }
        return () => document.body.classList.remove('overflow-hidden');
    }, [isChecking, isLoading, telegramState, isHealthy]);

    return (
        <AuthContext.Provider value={{ user, isLoading, telegramState }}>
            {/* 1. Render the app as soon as access is not explicitly denied to initialize in the background */}
            {telegramState !== 'denied' && children}

            {/* 2. Show appropriate overlay until ready or if restricted */}
            {isChecking && <LoadingScreen message={t('loading.checking')} />}

            {!isChecking && !isHealthy && (
                <LoadingScreen
                    title={t('maintenance.title')}
                    message={t('maintenance.message')}
                />
            )}

            {!isChecking && isHealthy && (
                <>
                    {isLoading && telegramState === 'shim' && <LoadingScreen />}
                    {telegramState === 'denied' && (
                        <LoadingScreen
                            title={t('access.restricted')}
                            message={t('access.telegramRequired')}
                            showSpinner={false}
                        />
                    )}
                </>
            )}
        </AuthContext.Provider>
    );
}

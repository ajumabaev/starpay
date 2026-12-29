declare global {
  interface Window {
    /** Set by the boot loader: false = telegram-web-app.js was skipped (plain browser / crawler). */
    __starpayTg?: boolean;
    /** Set by the boot loader once telegram-web-app.js finished loading, errored, or was skipped. */
    __starpayTgReady?: boolean;
    Telegram?: {
      WebApp: {
        // Absent on clients older than Bot API 6.1.
        BackButton?: {
          show(): void;
          hide(): void;
          onClick(callback: () => void): void;
          offClick(callback: () => void): void;
        };
        version?: string;
        isVersionAtLeast?(version: string): boolean;
        /** Telegram client theme — used when app preference is `system`. */
        colorScheme?: "light" | "dark" | string;
        ready?(): void;
        expand?(): void;
        isExpanded?: boolean;
        /** Current visible height (shrinks when the soft keyboard is open). */
        viewportHeight?: number;
        /** Lasting visible height without the keyboard. */
        viewportStableHeight?: number;
        requestFullscreen?(): void;
        exitFullscreen?(): void;
        isFullscreen?: boolean;
        lockOrientation?(): void;
        unlockOrientation?(): void;
        setHeaderColor?(color: string): void;
        setBackgroundColor?(color: string): void;
        setBottomBarColor?(color: string): void;
        disableVerticalSwipes?(): void;
        enableVerticalSwipes?(): void;
        safeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
        contentSafeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
        onEvent?(eventType: string, callback: (...args: unknown[]) => void): void;
        offEvent?(eventType: string, callback: (...args: unknown[]) => void): void;
        initData?: string;
        initDataUnsafe?: {
          user?: {
            id?: number;
            username?: string;
            first_name?: string;
            last_name?: string;
            photo_url?: string;
            language_code?: string;
          };
          start_param?: string;
        };
        openTelegramLink?(url: string): void;
        openLink?(url: string, options?: { try_instant_view?: boolean }): void;
        close?(): void;
      };
    };
  }
}

export {};

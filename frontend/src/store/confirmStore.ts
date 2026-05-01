import { create } from 'zustand';

interface ConfirmOptions {
    title?: string;
    message: string;
}

interface ConfirmStore {
    open: boolean;
    title: string;
    message: string;
    resolve: ((result: boolean) => void) | null;
    confirm: () => void;
    cancel: () => void;
    ask: (options: ConfirmOptions) => Promise<boolean>;
}

export const useConfirmStore = create<ConfirmStore>((set, get) => ({
    open: false,
    title: 'Confirm Action',
    message: 'Are you sure you want to proceed?',
    resolve: null,

    confirm: () => {
        get().resolve?.(true);
        set({ open: false, resolve: null });
    },

    cancel: () => {
        get().resolve?.(false);
        set({ open: false, resolve: null });
    },

    ask: ({ title = 'Confirmation', message }) => {
        return new Promise<boolean>((resolve) => {
            set({ open: true, title, message, resolve });
        });
    },
}));

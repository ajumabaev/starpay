import { create } from 'zustand';

export type ToastType = 'success' | 'error' | 'info' | 'warning';

export interface ToastItem {
    id: string;
    message: string;
    type: ToastType;
    duration: number;
    bgColor?: string;
    textColor?: string;
}

interface ToastStore {
    queue: ToastItem[];
    activeToasts: ToastItem[];
    show: (params: { message: string; type?: ToastType; duration?: number; bgColor?: string; textColor?: string }) => void;
    dismiss: (id: string) => void;
    processQueue: () => void;
}

export const useToastStore = create<ToastStore>((set, get) => ({
    queue: [],
    activeToasts: [],

    show: ({ message, type = 'info', duration = 5000, bgColor, textColor }) => {
        const id = Math.random().toString(36).slice(2);
        const newItem = { id, message, type, duration, bgColor, textColor };

        set((state) => {
            const updated = [newItem, ...state.activeToasts];

            return {
                activeToasts: updated
            };
        });

        setTimeout(() => {
            const state = get();
            if (state.activeToasts.length > 2) {
                const last = state.activeToasts[state.activeToasts.length - 1];
                if (last) {
                    state.dismiss(last.id);
                }
            }
        }, 50);
    },

    dismiss: (id) => {
        set((state) => ({
            activeToasts: state.activeToasts.filter((t) => t.id !== id),
        }));

        setTimeout(() => {
            get().processQueue();
        }, 300);
    },

    processQueue: () => {
        set((state) => {
            if (state.activeToasts.length < 2 && state.queue.length > 0) {
                const nextItem = state.queue[0];
                return {
                    queue: state.queue.slice(1),
                    activeToasts: [nextItem, ...state.activeToasts],
                };
            }
            return state;
        });
    }
}));

/** Global shorthand: window.showToast equivalent */
export const showToast = (
    message: string,
    type: ToastType = 'info',
    duration = 5000
) => useToastStore.getState().show({ message, type, duration });

import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { X, CheckCircle, AlertTriangle, Info } from 'lucide-react';
import { useToastStore, type ToastItem } from '@/store/toastStore';
import { cn } from '@/lib/utils';

function getToastClasses(toast: ToastItem) {
    if (toast.bgColor || toast.textColor) return '';
    if (toast.type === 'success') return 'bg-[#03140A] text-success border-success';
    if (toast.type === 'error') return 'bg-[#180707] text-error border-error';
    return 'bg-[#0A0D14] text-accent border-accent';
}

function ToastIcon({ type }: { type: ToastItem['type'] }) {
    if (type === 'success') return <CheckCircle className="w-5 h-5 shrink-0" />;
    if (type === 'error') return <AlertTriangle className="w-5 h-5 shrink-0" />;
    return <Info className="w-5 h-5 shrink-0" />;
}

function ToastItemUI({ toast, index, dismiss }: { toast: ToastItem, index: number, dismiss: (id: string) => void }) {
    const [isHovered, setIsHovered] = useState(false);

    useEffect(() => {
        if (isHovered) return;
        const timer = setTimeout(() => dismiss(toast.id), toast.duration);
        return () => clearTimeout(timer);
    }, [toast.id, toast.duration, dismiss, isHovered]);

    return (
        <motion.div
            layout="position"
            initial={{ opacity: 0, y: -48, scale: 0.9 }}
            animate={{
                opacity: index === 2 ? 0 : 1,
                y: index * 12,
                scale: 1 - (index * 0.05),
                zIndex: 100 - index
            }}
            exit={{ opacity: 0, scale: 0.8, y: -48 }}
            transition={{
                layout: {
                    type: "spring",
                    stiffness: 500,
                    damping: 40
                },
                type: "spring",
                stiffness: 400,
                damping: 25,
                mass: 1,
            }}
            onMouseEnter={() => setIsHovered(true)}
            onMouseLeave={() => setIsHovered(false)}
            onTouchStart={() => setIsHovered(true)}
            onTouchEnd={() => setIsHovered(false)}
            className="absolute left-0 right-0 pointer-events-auto"
        >
            <div
                className={cn(
                    'flex items-center gap-2.5 px-4 py-3 rounded-full shadow-[0_8px_30px_rgb(0,0,0,0.5)] border',
                    getToastClasses(toast)
                )}
                style={{
                    ...(toast.bgColor ? { backgroundColor: toast.bgColor } : {}),
                    ...(toast.textColor ? { color: toast.textColor, borderColor: toast.textColor } : {}),
                }}
            >
                <ToastIcon type={toast.type} />
                <span className="text-sm font-medium flex-1 drop-shadow-md">{toast.message}</span>
                <button
                    type="button"
                    onClick={() => dismiss(toast.id)}
                    className="shrink-0 p-0.5 hover:opacity-75 transition-opacity"
                >
                    <X className="w-4 h-4" />
                </button>
            </div>
        </motion.div>
    );
}

export function Toast() {
    const { activeToasts, dismiss } = useToastStore();

    return (
        <div className="fixed top-5 z-[100] px-4 left-0 right-0 flex flex-col items-center pointer-events-none">
            <div className="w-full max-w-[480px] relative">
                <AnimatePresence mode="popLayout">
                    {activeToasts.slice(0, 3).map((toast, index) => (
                        <ToastItemUI key={toast.id} toast={toast} index={index} dismiss={dismiss} />
                    ))}
                </AnimatePresence>
            </div>
        </div>
    );
}

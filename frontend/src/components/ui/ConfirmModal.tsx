import { AnimatePresence, motion } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import { AlertTriangle } from 'lucide-react';
import { useConfirmStore } from '@/store/confirmStore';

export function ConfirmModal() {
    const { t } = useTranslation();
    const { open, title, message, confirm, cancel } = useConfirmStore();

    return (
        <AnimatePresence>
            {open && (
                <motion.div
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.15 }}
                    className="fixed inset-0 z-[110] flex items-center justify-center p-4"
                    onKeyDown={(e) => e.key === 'Escape' && cancel()}
                >
                    <div
                        className="absolute inset-0 bg-[#00000099] backdrop-blur-sm"
                        onClick={cancel}
                    />

                    {/* Modal */}
                    <motion.div
                        initial={{ opacity: 0, scale: 0.95, y: 8 }}
                        animate={{ opacity: 1, scale: 1, y: 0 }}
                        exit={{ opacity: 0, scale: 0.95, y: 8 }}
                        transition={{ duration: 0.15 }}
                        className="relative w-full max-w-sm bg-secondary rounded-3xl p-6 shadow-2xl"
                    >
                        <div className="flex flex-col gap-4 text-center">
                            {/* Icon */}
                            <div className="flex justify-center">
                                <div className="w-12 h-12 rounded-full bg-[#F549271A] flex items-center justify-center text-error border border-[#F5492733]">
                                    <AlertTriangle className="w-6 h-6" />
                                </div>
                            </div>

                            {/* Text */}
                            <div className="space-y-2">
                                <h3 className="text-lg font-semibold text-on-primary">{title}</h3>
                                <p className="text-sm text-on-secondary leading-relaxed">{message}</p>
                            </div>

                            {/* Buttons */}
                            <div className="flex gap-3 mt-2">
                                <button
                                    type="button"
                                    onClick={cancel}
                                    className="flex-1 py-3 px-4 rounded-full border border-[#FFFFFF0D] bg-[#FFFFFF0D] text-sm font-medium text-on-primary"
                                >
                                    {t('common.cancel')}
                                </button>
                                <button
                                    type="button"
                                    onClick={confirm}
                                    className="flex-1 py-3 px-4 rounded-full bg-error text-sm font-medium text-white"
                                >
                                    {t('common.confirm')}
                                </button>
                            </div>
                        </div>
                    </motion.div>
                </motion.div>
            )}
        </AnimatePresence>
    );
}

import { useState } from 'react';
import { AppLayout } from '@/components/layout/AppLayout';
import { Header } from '@/components/layout/Header';
import { useTranslation } from 'react-i18next';
import { ChevronDown } from "lucide-react";
import { motion, AnimatePresence } from 'framer-motion';


function ButtonItem({
    question,
    answer,
    isOpen,
    onClick,
    isLast,
}: {
    question: string;
    answer: string;
    isOpen: boolean;
    onClick: () => void;
    isLast: boolean;
}) {
    return (
        <div>
            <button
                type="button"
                onClick={onClick}
                className="w-full text-left flex px-[21px] py-3.5 gap-[25px] justify-betweeen items-center"
            >
                <span className={`flex justify-left items-center flex-1 text-sm font-medium` + (isOpen ? " text-accent" : " text-white")}>
                    {question}
                </span>

                <motion.div
                    animate={{ rotate: isOpen ? 180 : 0 }}
                    transition={{ duration: 0.2 }}
                    className='ml-2 flex justify-end items-center'
                >
                    <ChevronDown className={`h-5 w-5` + (isOpen ? " text-accent" : " text-gray-400")} />
                </motion.div>
            </button>

            <AnimatePresence>
                {isOpen && (
                    <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.3, ease: "easeInOut" }}
                        className="overflow-hidden"
                    >
                        <div className="px-[21px] pb-4 text-sm text-gray-400 leading-relaxed">
                            {answer}
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>

            <div className='w-full flex justify-center items-center px-3.5 pb-1'>
                <hr className={`w-full h-0 border-t` + (isOpen && !isLast ? " border-[#7A7A7A33]" : " border-transparent")} />
            </div>
        </div>
    );
}

export function FAQPage() {
    const { t } = useTranslation();
    const [openIndex, setOpenIndex] = useState<number | null>(null);

    const faqData = t("pages.faq.list", { returnObjects: true });

    const faqList = faqData ? Object.values(faqData) as Array<{ question: string; answer: string }> : [];

    const toggleItem = (index: number) => {
        setOpenIndex(openIndex === index ? null : index);
    };

    return (
        <AppLayout hideNav={true}>
            <Header title={t("pages.faq.title")} backUrl="/profile" />

            <main className="pb-24">
                <div className="py-3.5 flex flex-col">
                    <div
                        className="flex flex-col bg-secondary py-1 -mx-3.5"
                    >
                        {Array.isArray(faqList) && faqList.map((item, index) => (
                            <ButtonItem
                                key={index}
                                question={item.question}
                                answer={item.answer}
                                isOpen={openIndex === index}
                                onClick={() => toggleItem(index)}
                                isLast={index === faqList.length - 1}
                            />
                        ))}
                    </div>
                </div>
            </main>
        </AppLayout>
    );
}
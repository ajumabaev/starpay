import { ChevronLeft, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

export interface Tab {
    name: string;
    url: string;
}

interface HeaderProps {
    title?: string;
    backUrl?: string;
    rightUrl?: string;
    rightIcon?: 'x' | 'chevron-left';
    tabs?: Tab[];
    activeTab?: string;
    onTabChange?: (name: string) => void;
}

export function Header({
    title,
    backUrl,
    rightUrl,
    rightIcon,
    tabs,
    activeTab,
    onTabChange,
}: HeaderProps) {
    if (!title && !tabs) return <div id="page-header" />;

    return (
        <div
            id="page-header"
            className="sticky top-0 px-3.5 pt-2.5 -mx-3.5 bg-primary z-50"
        >
            {title && (
                <header className="pb-4.5 z-40">
                    <div className='flex items-center justify-center relative'>
                        {backUrl && (
                            <div className="absolute left-0 top-1/2 -translate-y-1/2">
                                <Link to={backUrl} className="p-2 flex items-center justify-center">
                                    <ChevronLeft className="w-6 h-6 text-on-primary" />
                                </Link>
                            </div>
                        )}
                        <h1 className="text-base font-semibold text-on-primary">{title}</h1>
                        {rightUrl && (
                            <div className="absolute right-0 top-1/2 -translate-y-1/2">
                                <Link to={rightUrl} className="p-2 flex items-center justify-center">
                                    {rightIcon === 'x' && <X className="w-6 h-6 text-on-primary" />}
                                    {rightIcon === 'chevron-left' && <ChevronLeft className="w-6 h-6 text-on-primary" />}
                                </Link>
                            </div>
                        )}
                    </div>
                </header>
            )}

            {tabs && tabs.length > 0 && (
                <div className="mb-2.5 border-b border-gray-700">
                    <div className="flex items-center">
                        {tabs.map((tab) => (
                            <Link
                                key={tab.name}
                                to={tab.url}
                                onClick={() => onTabChange?.(tab.name)}
                                className={cn(
                                    'flex-1 flex items-center justify-center border-b p-2 h-14',
                                    tab.name === activeTab ? 'border-white' : 'border-transparent'
                                )}
                            >
                                <span
                                    className={cn(
                                        'text-xs font-medium',
                                        tab.name === activeTab ? 'text-white' : 'text-gray-400'
                                    )}
                                >
                                    {tab.name}
                                </span>
                            </Link>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}

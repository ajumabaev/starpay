import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Search, Info, X, ChevronDown, User } from 'lucide-react';
import { motion } from 'framer-motion';
import { Header } from '@/components/layout/Header';
import { AppLayout } from '@/components/layout/AppLayout';
import { BottomNavbar } from '@/components/layout/BottomNavbar';
import { StarIcon } from '@/components/ui/StarIcon';
import { useStarsConfig } from '@/hooks/useStarsConfig';
import { useValidateUsername } from '@/hooks/useValidateUsername';
import { useCreateOrder } from '@/hooks/useOrders';
import { showToast } from '@/store/toastStore';
import { formatNumber } from '@/lib/utils';
import { cn } from '@/lib/utils';



export function StarsPage() {
    const navigate = useNavigate();
    const { t } = useTranslation();
    
    const TABS = [
        { name: t('pages.stars.title'), url: '/stars' },
        { name: t('pages.orders.tabName'), url: '/orders' },
    ];
    const { data: config } = useStarsConfig();
    const { validatedUsername, displayName, photoUrl, status, validate, reset } = useValidateUsername();
    const createOrder = useCreateOrder();

    const minStars = config?.min_stars ?? 50;
    const maxStars = config?.max_stars ?? 3000;
    const pricePerStar = config?.price_per_star ?? 220;
    const packages = config?.packages ?? [];

    const [inputValue, setInputValue] = useState('');
    const [quantity, setQuantity] = useState('');
    const [selectedPkgId, setSelectedPkgId] = useState<number | null>(null);
    const [showMore, setShowMore] = useState(false);
    const [priceDisplay, setPriceDisplay] = useState('');
    const [qtyError, setQtyError] = useState('');
    const [usernameError, setUsernameError] = useState('');
    const [imgError, setImgError] = useState(false);
    const qtyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    // Reset image error when validation status or photoUrl changes
    useEffect(() => {
        setImgError(false);
    }, [status, photoUrl]);

    const isLoading = status === 'loading';
    const isLocked = status === 'valid' || isLoading;
    let isMe = false;

    // Update username error based on status
    useEffect(() => {
        if (status === 'not_found') setUsernameError(t('pages.stars.recipientError'));
        else setUsernameError('');
    }, [status, t]);

    const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        if (isLocked) return;
        const val = e.target.value;
        setInputValue(val);
        setUsernameError('');
    };

    const handleInputBlur = () => {
        if (isLocked || !inputValue.trim()) return;

        validate(inputValue);
    };

    const handleUsernameSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        if (!isLocked && inputValue.trim()) validate(inputValue);
    };

    const handleClear = () => {
        if (isLoading) return;
        if (status === 'valid') {
            reset();
            setInputValue('');
            setUsernameError('');
        } else {
            setInputValue('');
        }
    };

    const handleBuyForMyself = () => {
        reset(); setInputValue(''); setUsernameError('');
        const tg = (window as any).Telegram?.WebApp;
        const username = tg?.initDataUnsafe?.user?.username;

        if (!username) {
            showToast('To buy Stars, please set a Username in Telegram settings.', 'error');
            return;
        }
        setInputValue(username);
        validate(username);
    };

    const handleSelectPackage = (pkg: { id: number; amount: number; price: number }) => {
        setSelectedPkgId(pkg.id);
        setQuantity(String(pkg.amount));
        setQtyError('');
        setPriceDisplay(formatNumber(pkg.price) + ' UZS');
        // Deselect all others handled by state
    };

    const handleQtyChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        setSelectedPkgId(null);
        const val = e.target.value;
        setQuantity(val);
        setQtyError('');
        setPriceDisplay('');
        if (qtyTimerRef.current) clearTimeout(qtyTimerRef.current);
        if (val) {
            qtyTimerRef.current = setTimeout(() => {
                const qty = parseInt(val) || 0;
                if (qty < minStars) {
                    setQtyError(t('pages.stars.quantityError'));
                } else if (qty > maxStars) {
                    setQtyError(t('pages.stars.quantityError'));
                } else {
                    setPriceDisplay(formatNumber(qty * pricePerStar) + ' UZS');
                }
            }, 750);
        }
    };

    const handleBuy = async () => {
        setUsernameError(''); setQtyError('');
        if (!inputValue.trim()) { setUsernameError(t('pages.stars.recipientError')); return; }
        if (!validatedUsername) { setUsernameError(t('pages.stars.recipientError')); return; }
        if (!quantity && !selectedPkgId) { setQtyError(t('pages.stars.quantityError')); return; }

        const qty = parseInt(quantity || '0');
        if (!selectedPkgId && (isNaN(qty) || qty < minStars || qty > maxStars)) {
            setQtyError(t('pages.stars.quantityError'));
            return;
        }

        try {
            const order = await createOrder.mutateAsync({
                recipient: validatedUsername,
                quantity: qty,
                category: 'stars',
                product_id: selectedPkgId ?? undefined,
            });
            navigate('/success', { state: { order } });
        } catch (err: any) {
            const data = err?.response?.data;
            // If duplicate order (409), do not show manual toast; rely on websocket notification
            if (!(err?.response?.status === 409 && data?.notify)) {
                const msg = data?.error || data?.detail || t('common.error');
                showToast(msg, 'error');
            }
        }
    };

    // Recipient icon logic
    const showAvatar = status === 'valid' && !!photoUrl && !imgError;
    const showAvatarFallback = status === 'valid' && (!photoUrl || imgError);
    const showError = status === 'not_found';
    const showSearch = !showAvatar && !showAvatarFallback && !showError;

    const visiblePackages = showMore ? packages : packages.slice(0, 3);

    return (
        <AppLayout
            subNav={
                <BottomNavbar
                    id="buy-btn"
                    onClick={handleBuy}
                    disabled={createOrder.isPending}
                >
                    {createOrder.isPending ? t('common.loading') : t('common.buy')}
                </BottomNavbar>
            }
        >
            <Header tabs={TABS} activeTab={t('pages.stars.title')} />
            <main className="pb-28">
                <div className="space-y-4.5 py-5">

                    {/* ── Recipient ── */}
                    <div className="flex flex-col gap-3">
                        <div className="flex justify-between">
                            <h2 className="text-sm font-medium flex items-center">{t('pages.stars.recipient')}</h2>
                            {!isMe && (
                                <button
                                    type="button"
                                    id="buy-for-myself-btn"
                                    onClick={handleBuyForMyself}
                                    className="text-[12.5px] font-medium tracking-wider text-accent"
                                >
                                    {t('pages.stars.buyForMyself')}
                                </button>
                            )}
                        </div>
                        <form onSubmit={handleUsernameSubmit} className="flex-1">
                        <label className={cn("flex-1 cursor-text relative", isLocked && "cursor-default")}>
                            {/* Search icon */}
                            {showSearch && !isLoading && (
                                <Search className="w-6 h-6 absolute top-1/2 text-on-secondary -translate-y-1/2 left-3 transition-opacity duration-200" strokeWidth={1.5} />
                            )}
                            {/* Error icon */}
                            {showError && !isLoading && (
                                <Info className="w-6 h-6 absolute top-1/2 text-error -translate-y-1/2 left-3 transition-opacity duration-200" strokeWidth={1.5} />
                            )}
                            {/* Avatar */}
                            {showAvatar && !isLoading && (
                                <img
                                    src={photoUrl!}
                                    alt="User avatar"
                                    className="w-7 h-7 absolute top-1/2 -translate-y-1/2 left-3 bg-on-secondary rounded-full object-cover"
                                    onError={() => setImgError(true)}
                                />
                            )}
                            {/* Avatar Fallback */}
                            {showAvatarFallback && !isLoading && (
                                <User className="w-6 h-6 absolute top-1/2 text-on-secondary -translate-y-1/2 left-3 transition-opacity duration-200" strokeWidth={1.5} />
                            )}
                            {/* Loading spinner */}
                            {isLoading && (
                                <div className="absolute top-1/2 -translate-y-1/2 left-3 w-6 h-6">
                                    <div className="w-6 h-6 rounded-full border-2 border-[#FFFFFF1A] border-t-accent animate-spin" />
                                </div>
                            )}

                            <input
                                type="text"
                                id="recipient-input"
                                name="username"
                                enterKeyHint="search"
                                placeholder={t('pages.stars.enterUsername')}
                                value={isLocked ? (displayName ?? inputValue) : inputValue}
                                onChange={handleInputChange}
                                onBlur={handleInputBlur}
                                readOnly={isLocked}
                                autoComplete="off"
                                autoCorrect="off"
                                spellCheck="false"
                                className={cn(
                                    'w-full h-12 focus:outline-none focus:ring-1 focus:ring-accent text-[13px] placeholder-on-secondary text-on-primary py-3 pl-13 pr-10 bg-secondary rounded-full transition-colors',
                                    isLocked && 'read-only:focus:outline-none read-only:focus:ring-0 pointer-events-none cursor-default'
                                )}
                            />

                            {/* Clear button */}
                            {(isLocked || inputValue.length > 1) && (
                                <button
                                    type="button"
                                    id="recipient-clear-btn"
                                    onClick={handleClear}
                                    className="absolute top-1/2 -translate-y-1/2 right-3 text-on-secondary"
                                    aria-label="Clear"
                                >
                                    <X className="w-6 h-6" strokeWidth={1.5} />
                                </button>
                            )}
                        </label>
                        </form>
                        <span id="username-error" className="h-4 text-[13px] text-error">{usernameError}</span>
                    </div>

                    {/* ── Quantity ── */}
                    <div className="flex flex-col gap-3">
                        <h2 className="text-sm font-medium">{t('pages.stars.quantity')}</h2>
                        <label className="flex-1 cursor-text relative">
                            <StarIcon className="absolute top-1/2 -translate-y-1/2 left-3" />
                            <input
                                type="number"
                                id="quantity-input"
                                name="quantity"
                                placeholder={t('pages.stars.selectQuantity')}
                                min={minStars}
                                max={maxStars}
                                step={1}
                                value={quantity}
                                onChange={handleQtyChange}
                                className="w-full h-12 focus:outline-none focus:ring-1 focus:ring-accent text-[13px] placeholder-on-secondary text-on-primary py-3 pl-13 pr-16 bg-secondary rounded-full"
                            />
                            {priceDisplay && (
                                <span id="price-display" className="absolute top-1/2 -translate-y-1/2 right-3 text-[13px] font-medium text-right text-accent">
                                    {priceDisplay}
                                </span>
                            )}
                        </label>
                        <span id="quantity-error" className="h-4 text-[13px] text-error">{qtyError}</span>
                    </div>

                    {/* ── Divider ── */}
                    <div className="flex items-center gap-2.5 h-[11px]">
                        <hr className="flex-1 h-0 border-gray-400" />
                        <span className="text-[13px] text-on-primary">{t('pages.stars.or')}</span>
                        <hr className="flex-1 h-0 border-t border-gray-400" />
                    </div>

                    {/* ── Packages ── */}
                    <div className="flex flex-col gap-3">
                        <h2 className="text-sm font-medium">{t('pages.stars.packages')}</h2>
                        <div className="flex flex-col gap-2" id="packages-list">
                            {visiblePackages.map((pkg) => {
                                const isSelected = selectedPkgId === pkg.id;
                                return (
                                    <button
                                        key={pkg.id}
                                        type="button"
                                        onClick={() => handleSelectPackage(pkg)}
                                        className={cn(
                                            'package-btn border box-border flex items-center rounded-full pl-4 pr-4.5 py-4 gap-5 relative transition-colors',
                                            isSelected
                                                ? 'border-accent bg-[#2a2a2c]'
                                                : 'border-transparent bg-secondary'
                                        )}
                                    >
                                        <StarIcon />
                                        <h2 className="flex-1 text-left text-sm font-medium">{formatNumber(pkg.amount)} {t('common.stars')}</h2>
                                        <span className="text-[13px] text-on-secondary font-medium text-right">
                                            {formatNumber(pkg.price)} UZS
                                        </span>
                                    </button>
                                );
                            })}

                            {packages.length > 3 && (
                                <button
                                    type="button"
                                    id="show-more-btn"
                                    onClick={() => setShowMore((v) => !v)}
                                    className="flex justify-center items-center rounded-full pl-4 pr-4.5 py-4 gap-2 bg-secondary relative"
                                >
                                    <h2 className="text-sm font-medium" id="show-more-label">
                                        {showMore ? t('pages.stars.showLess') : t('pages.stars.showMore')}
                                    </h2>
                                    <motion.div
                                        animate={{ rotate: showMore ? 180 : 0 }}
                                        transition={{ duration: 0.2 }}
                                    >
                                        <ChevronDown className="w-5 h-5 text-on-secondary" />
                                    </motion.div>
                                </button>
                            )}
                        </div>
                    </div>

                </div>
            </main>
        </AppLayout>
    );
}

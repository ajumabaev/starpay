/* 
import { useTranslation } from 'react-i18next';
import { Trophy, Star, TrendingUp, Users } from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { AppLayout } from '@/components/layout/AppLayout';
import { useRankings, useRanks, type RankCategoryItem } from '@/hooks/useRewards';
import { formatNumber } from '@/lib/utils';
import { cn } from '@/lib/utils';

function LeaderboardCard({
    title,
    icon,
    items,
    scoreLabel
}: {
    title: string;
    icon: React.ReactNode;
    items: RankCategoryItem[];
    scoreLabel: string;
}) {
    const { t } = useTranslation();

    return (
        <div className="bg-secondary rounded-2xl p-4 flex flex-col gap-3">
            <div className="flex items-center gap-2 mb-1">
                {icon}
                <h3 className="text-sm font-semibold">{title}</h3>
            </div>

            {items && items.length > 0 ? (
                <div className="flex flex-col gap-2">
                    {items.map((item, idx) => (
                        <div key={item.id} className="flex justify-between items-center py-2 border-b border-[#FFFFFF0D] last:border-0 last:pb-0">
                            <div className="flex items-center gap-3">
                                <span className={cn(
                                    "text-xs font-bold w-4",
                                    idx === 0 ? "text-amber-400" :
                                        idx === 1 ? "text-gray-300" :
                                            idx === 2 ? "text-amber-600" : "text-on-secondary"
                                )}>
                                    #{idx + 1}
                                </span>
                                <span className="text-[13px] font-medium text-on-primary">
                                    {item.telegram_id}
                                </span>
                            </div>
                            <div className="flex items-center gap-1.5 bg-[#FFFFFF0D] px-2.5 py-1 rounded-full">
                                <span className="text-[11px] font-medium text-accent">
                                    {formatNumber(item.score)} {scoreLabel}
                                </span>
                            </div>
                        </div>
                    ))}
                </div>
            ) : (
                <div className="text-center py-4 text-[13px] text-on-secondary">
                    {t('pages.rankings.noData')}
                </div>
            )}
        </div>
    );
}

export function RankingsPage() {
    const { t } = useTranslation();
    const { data: rankings } = useRankings();
    const { data: myStats } = useRanks();

    const TABS = [
        { name: t('pages.stars.title'), url: '/stars' },
        { name: t('pages.referral.tabName'), url: '/referral' },
        // { name: t('pages.rankings.tabName'), url: '/rankings' },
        { name: t('pages.orders.tabName'), url: '/orders' },
    ];

    const currentCount = myStats?.completed_orders_count || 0;
    const currentPct = myStats?.current_percentage || 0;
    const nextPct = myStats?.next_percentage || 0;
    const claimable = myStats?.claimable_self_stars || 0;

    return (
        <AppLayout>
            <Header tabs={TABS} activeTab={t('pages.rankings.tabName')} />
            <main className="pb-24 pt-4 space-y-5 flex flex-col">

                <section className="bg-gradient-to-br from-accent/20 to-secondary rounded-2xl p-4 border border-accent/30 shadow-[0_0_20px_rgba(255,215,0,0.05)]">
                    <div className="flex justify-between items-start mb-3">
                        <div>
                            <h2 className="text-on-primary text-sm font-semibold">{t('pages.rankings.myRank')}</h2>
                            <p className="text-xs text-on-secondary mt-0.5">
                                {currentCount} completed orders
                            </p>
                        </div>
                        <div className="flex items-center gap-1 bg-accent/20 px-2.5 py-1 rounded-full border border-accent/30">
                            <Star className="w-3.5 h-3.5 text-accent" fill="currentColor" />
                            <span className="text-[12px] font-bold text-accent">{formatNumber(claimable)} claimable</span>
                        </div>
                    </div>

                    <div className="flex items-center gap-3">
                        <div className="flex-1 h-2 bg-black/40 rounded-full overflow-hidden">
                            <div
                                className="h-full bg-accent rounded-full relative"
                                style={{ width: `${Math.min(100, Math.max(10, (currentPct / nextPct) * 100))}%` }}
                            />
                        </div>
                        <span className="text-xs font-bold text-accent">{currentPct}%</span>
                    </div>
                    {currentPct < nextPct && (
                        <p className="text-[11px] text-on-secondary mt-2 text-right">
                            Next rank unlocks {nextPct}% discount
                        </p>
                    )}
                </section>

                <div className="space-y-4">
                    <LeaderboardCard
                        title={t('pages.rankings.buyers')}
                        icon={<Trophy className="w-4 h-4 text-amber-400" />}
                        items={rankings?.buyers || []}
                        scoreLabel="orders"
                    />

                    <LeaderboardCard
                        title={t('pages.rankings.referrers')}
                        icon={<Users className="w-4 h-4 text-emerald-400" />}
                        items={rankings?.referrers || []}
                        scoreLabel="friends"
                    />

                    <LeaderboardCard
                        title={t('pages.rankings.earners')}
                        icon={<Star className="w-4 h-4 text-accent" />}
                        items={rankings?.earners || []}
                        scoreLabel="stars"
                    />

                    <LeaderboardCard
                        title={t('pages.rankings.weekly')}
                        icon={<TrendingUp className="w-4 h-4 text-blue-400" />}
                        items={rankings?.weekly || []}
                        scoreLabel="orders"
                    />
                </div>
            </main>
        </AppLayout>
    );
}
*/


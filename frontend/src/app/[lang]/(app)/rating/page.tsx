"use client";

import { HomeLeaderboardCard } from "@/components/home/home-leaderboard-card";
import { PageContainer } from "@/components/layout/page-section";

export default function RatingPage() {
  return (
    <PageContainer maxWidth="buy-form" className="flex min-h-0 flex-1 flex-col gap-3 lg:gap-4">
      <HomeLeaderboardCard />
    </PageContainer>
  );
}

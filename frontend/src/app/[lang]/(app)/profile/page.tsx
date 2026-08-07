"use client";

import { PageContainer } from "@/components/layout/page-section";
import { ProfileNavPanels } from "@/components/profile/profile-nav-panels";
import { ProfileUserCard } from "@/components/profile/profile-user-card";

export default function ProfilePage() {
  return (
    <PageContainer className="flex flex-col gap-2">
      <ProfileUserCard />
      <ProfileNavPanels />
    </PageContainer>
  );
}

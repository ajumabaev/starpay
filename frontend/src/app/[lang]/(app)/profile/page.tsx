"use client";

import { PageContainer } from "@/components/layout/page-section";
import { ProfileDesktopHubRedirect } from "@/components/profile/profile-desktop-hub-redirect";
import { ProfileNavPanels } from "@/components/profile/profile-nav-panels";
import { ProfileSignOutButton } from "@/components/profile/profile-sign-out-button";
import { ProfileUserCard } from "@/components/profile/profile-user-card";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";

export default function ProfilePage() {
  const desktopBrowser = useBrowserDesktopShell();
  usePageOnboardingReady("/profile", true);

  if (desktopBrowser) {
    return <ProfileDesktopHubRedirect />;
  }

  return (
    <PageContainer className="flex flex-col gap-2 pb-4">
      <ProfileUserCard />
      <ProfileNavPanels />
      <div className="mt-4">
        <ProfileSignOutButton />
      </div>
    </PageContainer>
  );
}

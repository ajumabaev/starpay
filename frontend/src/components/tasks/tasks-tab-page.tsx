"use client";

import { Gift } from "@phosphor-icons/react";
import { useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { TaskCard } from "@/components/tasks/task-card";
import { SegmentedTabNav } from "@/components/ui/segmented-tab-nav";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { useTasksInfiniteQuery } from "@/lib/hooks/use-tasks";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { markQueryCacheStale } from "@/lib/query-cache";
import type { TasksTab } from "@/lib/tasks";

const TABS: {
  id: TasksTab;
  href: string;
  labelKey: "tasksTabSpecial" | "tasksTabReferrals" | "tasksTabBuys";
  emptyKey: "tasksEmptySpecial" | "tasksEmptyReferrals" | "tasksEmptyBuys";
}[] = [
  { id: "special", href: "/tasks/special", labelKey: "tasksTabSpecial", emptyKey: "tasksEmptySpecial" },
  {
    id: "referrals",
    href: "/tasks/referrals",
    labelKey: "tasksTabReferrals",
    emptyKey: "tasksEmptyReferrals",
  },
  { id: "buys", href: "/tasks/buys", labelKey: "tasksTabBuys", emptyKey: "tasksEmptyBuys" },
];

function TaskListSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-1.5 lg:grid-cols-2">
      {Array.from({ length: 10 }).map((_, i) => (
        <Skeleton key={i} className="h-[72px] w-full rounded-[12px]" />
      ))}
    </div>
  );
}

export function TasksTabPage({ tab }: { tab: TasksTab }) {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const active = TABS.find((row) => row.id === tab) || TABS[0];

  const {
    items,
    loading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    reload,
  } = useTasksInfiniteQuery(tab, Boolean(user));

  useEffect(() => {
    if (!user || tab !== "special") return;
    void apiFetch<{ claimable_ids?: number[]; touched?: boolean }>("/tasks/bot-open", {
      method: "POST",
    })
      .then((res) => {
        const unlocked = Array.isArray(res?.claimable_ids) && res.claimable_ids.length > 0;
        if (unlocked || res?.touched) {
          markQueryCacheStale("tasks:");
          void reload();
        }
      })
      .catch(() => undefined);
  }, [user?.id, tab, reload]);

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  usePageOnboardingReady(active.href, !loading, {
    emptyList: !loading && items.length === 0,
  });

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      <div data-onboard="tasks-tabs">
        <SegmentedTabNav
          ariaLabel={t.navTasks}
          activeId={tab}
          items={TABS.map((row) => ({
            id: row.id,
            href: row.href,
            label: t[row.labelKey],
          }))}
        />
      </div>

      {loading && items.length === 0 ? (
        <TaskListSkeleton />
      ) : items.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Gift size={34} weight="fill" />
          </span>
          <p className="text-center text-sm text-muted-foreground">
            {t[active.emptyKey] || t.tasksEmpty}
          </p>
        </div>
      ) : (
        <div className="relative grid grid-cols-1 gap-1.5 lg:grid-cols-2">
          {items.map((task, index) => (
            <div key={task.code} className="min-w-0" data-onboard={index === 0 ? "tasks-card" : undefined}>
              <TaskCard task={task} onChanged={reload} />
            </div>
          ))}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
          {loadingMore ? <Skeleton className="h-[72px] w-full rounded-[12px]" /> : null}
        </div>
      )}
    </PageContainer>
  );
}

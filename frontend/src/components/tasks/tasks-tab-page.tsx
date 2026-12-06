"use client";

import { Gift, Trophy } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { TaskCard } from "@/components/tasks/task-card";
import { SegmentedTabNav } from "@/components/ui/segmented-tab-nav";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { useAllTasksSections } from "@/lib/hooks/use-tasks";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import { cn } from "@/lib/cn";
import type { TaskItem, TasksTab } from "@/lib/tasks";

type GiveawaysInnerTab = "active" | "completed";

export type TasksPageTab = "tasks" | "giveaways";

const PAGE_TABS: {
  id: TasksPageTab;
  href: string;
  labelKey: "tasksTabTasks" | "tasksTabGiveaways";
}[] = [
  { id: "tasks", href: "/tasks", labelKey: "tasksTabTasks" },
  { id: "giveaways", href: "/tasks/giveaways", labelKey: "tasksTabGiveaways" },
];

const SECTIONS: {
  id: TasksTab;
  labelKey: "tasksTabSpecial" | "tasksTabReferrals" | "tasksTabBuys";
}[] = [
  { id: "special", labelKey: "tasksTabSpecial" },
  { id: "referrals", labelKey: "tasksTabReferrals" },
  { id: "buys", labelKey: "tasksTabBuys" },
];

function TaskListSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-1.5 lg:grid-cols-2">
      {Array.from({ length: 8 }).map((_, i) => (
        <Skeleton key={i} className="h-[72px] w-full rounded-[12px]" />
      ))}
    </div>
  );
}

function EmptyState({
  message,
  compact = false,
}: {
  message: string;
  compact?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-1 flex-col items-center justify-center gap-3 px-4",
        compact ? "py-10" : "py-16",
      )}
    >
      <span
        className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
        style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
        aria-hidden
      >
        <Gift size={34} weight="fill" />
      </span>
      <p className="text-center text-sm text-muted-foreground">{message}</p>
    </div>
  );
}

function GiveawaysBox({ t }: { t: Record<string, string> }) {
  const [innerTab, setInnerTab] = useState<GiveawaysInnerTab>("active");
  const emptyMessage =
    innerTab === "active" ? t.tasksEmptyGiveawaysActive : t.tasksEmptyGiveawaysCompleted;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[16px] bg-surface">
      <div
        className="border-b border-border/60 px-2"
        role="tablist"
        aria-label={t.tasksTabGiveaways}
      >
        <div className="flex items-stretch">
          {(
            [
              { id: "active" as const, label: t.giveawaysTabActive },
              { id: "completed" as const, label: t.giveawaysTabCompleted },
            ] as const
          ).map((row) => {
            const active = innerTab === row.id;
            return (
              <button
                key={row.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setInnerTab(row.id)}
                className={cn(
                  "flex h-11 flex-1 items-center justify-center border-b-2 px-2",
                  "text-xs font-semibold transition",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "border-primary text-primary"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {row.label}
              </button>
            );
          })}
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col p-3">
        <EmptyState message={emptyMessage || t.tasksEmptyGiveaways} compact />
      </div>
    </div>
  );
}

function TaskSection({
  title,
  items,
  onChanged,
  onboardFirst,
}: {
  title: string;
  items: TaskItem[];
  onChanged: () => void | Promise<void>;
  onboardFirst?: boolean;
}) {
  if (items.length === 0) return null;
  return (
    <section className="flex flex-col gap-2">
      <h2 className="px-0.5 text-sm font-semibold tracking-tight text-foreground">{title}</h2>
      <div className="grid grid-cols-1 gap-1.5 lg:grid-cols-2">
        {items.map((task, index) => (
          <div
            key={task.code}
            className="min-w-0"
            data-onboard={onboardFirst && index === 0 ? "tasks-card" : undefined}
          >
            <TaskCard task={task} onChanged={onChanged} />
          </div>
        ))}
      </div>
    </section>
  );
}

export function TasksTabPage({ tab }: { tab: TasksPageTab }) {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const sections = useAllTasksSections(Boolean(user) && tab === "tasks");

  useEffect(() => {
    if (!user || tab !== "tasks") return;
    void apiFetch<{ claimable_ids?: number[]; touched?: boolean }>("/tasks/bot-open", {
      method: "POST",
    })
      .then((res) => {
        const unlocked = Array.isArray(res?.claimable_ids) && res.claimable_ids.length > 0;
        if (unlocked || res?.touched) {
          void sections.reload();
        }
      })
      .catch(() => undefined);
  }, [user?.id, tab, sections.reload]);

  useEffect(() => {
    if (sections.error) showApiErrorToast(sections.error, locale);
  }, [sections.error, locale]);

  const totalTasks =
    sections.special.length + sections.referrals.length + sections.buys.length;

  usePageOnboardingReady(tab === "tasks" ? "/tasks" : "/tasks/giveaways", !sections.loading, {
    emptyList: tab === "tasks" && !sections.loading && totalTasks === 0,
  });

  const byTab: Record<TasksTab, TaskItem[]> = {
    special: sections.special,
    referrals: sections.referrals,
    buys: sections.buys,
  };

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      <div data-onboard="tasks-tabs">
        <SegmentedTabNav
          ariaLabel={t.navTasks}
          activeId={tab}
          items={PAGE_TABS.map((row) => ({
            id: row.id,
            href: row.href,
            label: t[row.labelKey],
            icon:
              row.id === "tasks" ? (
                <Trophy size={18} weight={tab === "tasks" ? "fill" : "regular"} />
              ) : (
                <Gift size={18} weight={tab === "giveaways" ? "fill" : "regular"} />
              ),
          }))}
        />
      </div>

      {tab === "giveaways" ? (
        <GiveawaysBox t={t} />
      ) : sections.loading && totalTasks === 0 ? (
        <TaskListSkeleton />
      ) : totalTasks === 0 ? (
        <EmptyState message={t.tasksEmpty} />
      ) : (
        <div className="flex flex-col gap-5">
          {SECTIONS.map((section, sectionIndex) => (
            <TaskSection
              key={section.id}
              title={t[section.labelKey]}
              items={byTab[section.id]}
              onChanged={sections.reload}
              onboardFirst={sectionIndex === 0}
            />
          ))}
        </div>
      )}
    </PageContainer>
  );
}

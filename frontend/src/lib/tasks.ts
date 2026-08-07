export type TaskMetric = "invite_count" | "buy_count" | "bot_open" | "channel_join" | string;
export type TaskCadence = "once" | "daily" | string;
export type TaskStatus = "active" | "completed" | "claimed" | string;

export type TaskItem = {
  code: string;
  title: string;
  description: string;
  cadence: TaskCadence;
  metric: TaskMetric;
  target_count: number;
  reward_amount: string;
  reward_asset: string;
  period_key: string;
  progress: number;
  status: TaskStatus;
  requires_proof: boolean;
  claimable_id?: number | null;
  metadata?: Record<string, unknown>;
};

export type TasksPage = {
  page: number;
  page_size: number;
  total: number;
  items: TaskItem[];
};

export type TasksTab = "special" | "referrals" | "buys";

export type ClaimableItem = {
  id: number;
  amount: string;
  asset_symbol: string;
  source_type: string;
  title: string;
  created_at: string;
};

export type ClaimablePage = {
  page: number;
  page_size: number;
  /** Pending row count (pagination). */
  total: number;
  total_amount?: string;
  items: ClaimableItem[];
};

export function claimableTotalCount(page: ClaimablePage): number {
  return typeof page.total === "number" ? page.total : page.items.length;
}

export function claimableTotalAmount(page: ClaimablePage | null | undefined, items: ClaimableItem[]): string {
  if (page?.total_amount) return page.total_amount;
  const sum = items.reduce((acc, row) => acc + Number(row.amount || 0), 0);
  return String(sum);
}

/**
 * i18n by task code first, then generic per-metric copy (so admin-created codes are
 * still localized), and only then the raw API title/description.
 */
export function localizedTaskCopy(
  task: Pick<TaskItem, "code" | "title" | "description" | "metric" | "target_count">,
  t: Record<string, string>,
): { title: string; description: string } {
  const code = (task.code || "").trim();
  const metric = (task.metric || "").trim();
  const count = Math.max(1, Number(task.target_count) || 1);

  const pick = (kind: "Title" | "Desc"): string => {
    const byCode = code ? t[`task${kind}_${code}`] : "";
    if (byCode) return byCode;
    const byMetric = metric ? t[`task${kind}Metric_${metric}`] : "";
    if (byMetric) return byMetric.replace("{count}", String(count));
    return "";
  };

  return {
    title: pick("Title") || task.title || code,
    description: pick("Desc") || task.description || "",
  };
}

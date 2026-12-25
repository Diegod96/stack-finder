import type { Metric } from "../api";

/** As ChartMetric in shapes.py. */
export type Side = Extract<Metric, "memory_gb" | "storage_gb" | "transfer_gb" | "monthly_users" | "emails" | "prompt_ktok"> | "needs_met";

/** Everything the page says or shows in its own way for one kind of tool. */
export type About = {
  title: string;
  /** Follows "No", "Which" and "Choosing a", and takes an "s" for many. */
  noun: string;
  article: "a" | "an";
  /** Every amount of this category, in the order shown. */
  amounts: Metric[];
  /** The amounts with a slider. The rest are in a drawer called `more`. */
  sliders: Metric[];
  more?: string;
  /** Always a column in the table and a meter in growth. Others only when a plan states them. */
  columns: Metric[];
  /** What the chart can set against cost. The first is shown first. */
  chart: Side[];
  /** Its needs also matter to other categories, so they are listed there as not used. */
  shared?: boolean;
};

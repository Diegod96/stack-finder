import type { About } from "./about";

const machine = {
  amounts: ["memory_gb", "storage_gb", "transfer_gb", "active_hours", "vcpu"],
  sliders: ["memory_gb", "storage_gb", "transfer_gb"],
  more: "Processors and busy hours",
  columns: ["memory_gb", "storage_gb", "transfer_gb"],
  chart: ["memory_gb", "storage_gb", "transfer_gb", "needs_met"],
  shared: true,
} satisfies Partial<About>;

export const database: About = { title: "Database", noun: "database", article: "a", ...machine };
export const app_hosting: About = { title: "App hosting", noun: "app host", article: "an", ...machine };
export const server: About = { title: "Server", noun: "server", article: "a", ...machine };

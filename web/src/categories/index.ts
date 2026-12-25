import type { Category } from "../api";
import type { About } from "./about";
import { ai_models } from "./ai-models.ts";
import { email } from "./email.ts";
import { app_hosting, database, server } from "./infrastructure.ts";
import { logins } from "./logins.ts";
import { payments } from "./payments.ts";

export type { Side } from "./about";

/** One entry for each kind of tool. The page offers only those the API has tools for. */
export const ABOUT: Record<Category, About> = {
  database,
  app_hosting,
  server,
  logins,
  payments,
  email,
  ai_models,
};

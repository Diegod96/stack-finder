import { Client } from "pg";

// Only one worker may send reminders at a time.
const LOCK_ID = 4182;

export async function runReminders(send: (invoiceId: string) => Promise<void>) {
  const client = new Client({ connectionString: process.env.DATABASE_URL });
  await client.connect();
  await client.query("SELECT pg_advisory_lock($1)", [LOCK_ID]);
  try {
    const late = await client.query("SELECT id FROM invoices WHERE due_on < now() AND paid_at IS NULL");
    for (const row of late.rows) await send(row.id);
  } finally {
    await client.query("SELECT pg_advisory_unlock($1)", [LOCK_ID]);
    await client.end();
  }
}

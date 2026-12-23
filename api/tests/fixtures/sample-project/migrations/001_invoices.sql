CREATE TABLE invoices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_email text NOT NULL,
  amount_cents bigint NOT NULL,
  due_on date NOT NULL,
  paid_at timestamptz
);

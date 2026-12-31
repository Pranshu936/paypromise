-- Single workspace business data. Account access is not connected to this schema yet.
CREATE TABLE invoices (
  id TEXT PRIMARY KEY, number TEXT NOT NULL, client_name TEXT NOT NULL,
  client_email TEXT NOT NULL DEFAULT '', client_phone TEXT NOT NULL DEFAULT '',
  amount_paise INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'INR',
  description TEXT NOT NULL DEFAULT '', issue_date TEXT NOT NULL, due_date TEXT NOT NULL,
  status TEXT NOT NULL, promised_date TEXT, paused INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX invoice_duplicate ON invoices (client_name COLLATE NOCASE, number COLLATE NOCASE);
CREATE TABLE followups (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL REFERENCES invoices(id), offset_days INTEGER NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL,
  scheduled_at TEXT, claimed_at TEXT, sent_at TEXT, provider_message_id TEXT, error TEXT
);
CREATE INDEX followups_due ON followups (state, scheduled_at);
CREATE INDEX followups_invoice ON followups (invoice_id);
CREATE TABLE events (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL REFERENCES invoices(id),
  actor TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX events_invoice ON events (invoice_id, created_at);
CREATE TABLE business_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1), business_name TEXT NOT NULL,
  reply_to_email TEXT NOT NULL, upi_id TEXT NOT NULL
);

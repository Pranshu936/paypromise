-- Owner accounts, hashed credentials/tokens, and durable rate-limit state.
CREATE TABLE accounts (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  mcp_token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  disabled INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  session_token_hash TEXT NOT NULL UNIQUE,
  csrf_token_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL
);
CREATE INDEX sessions_token ON sessions(session_token_hash);
CREATE INDEX sessions_account ON sessions(account_id);

CREATE TABLE rate_limits (
  bucket TEXT PRIMARY KEY,
  count INTEGER NOT NULL,
  window_started_at TEXT NOT NULL
);

ALTER TABLE invoices ADD COLUMN account_id TEXT REFERENCES accounts(id);
ALTER TABLE followups ADD COLUMN account_id TEXT REFERENCES accounts(id);
ALTER TABLE events ADD COLUMN account_id TEXT REFERENCES accounts(id);

DROP INDEX invoice_duplicate;
CREATE UNIQUE INDEX invoice_duplicate_account ON invoices(account_id, client_name COLLATE NOCASE, number COLLATE NOCASE);
CREATE INDEX invoices_account ON invoices(account_id, created_at);
CREATE INDEX followups_account ON followups(account_id, state, scheduled_at);
CREATE INDEX events_account ON events(account_id, created_at);

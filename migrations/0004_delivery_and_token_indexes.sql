-- Add retry state and a non-secret MCP lookup key for efficient authentication.
ALTER TABLE accounts ADD COLUMN mcp_token_key TEXT;
CREATE UNIQUE INDEX accounts_mcp_token_key ON accounts(mcp_token_key) WHERE mcp_token_key IS NOT NULL;
ALTER TABLE followups ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE followups ADD COLUMN next_attempt_at TEXT;
UPDATE followups SET state = 'pending', error = NULL WHERE state = 'failed';
CREATE INDEX followups_retry_due ON followups(state, next_attempt_at, scheduled_at);

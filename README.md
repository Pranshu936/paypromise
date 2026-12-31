# PayPromise

PayPromise is a Cloudflare Python Worker backed by D1.

## Test

```bash
uv run python -m unittest discover -s python_tests -v
```

## D1 migration

```bash
npx wrangler d1 migrations apply paypromise-db --local
npx wrangler d1 migrations apply paypromise-db --remote
```

## Claude MCP

The Worker exposes a Streamable HTTP JSON-RPC MCP endpoint:

```text
https://YOUR_WORKER_DOMAIN/mcp/YOUR_ACCOUNT_SECRET
```

Provision the first owner once, from the repository root, against production D1:

```bash
uv run python scripts/bootstrap_owner.py --remote --email owner@example.com
```

The command prompts for the password, atomically refuses to run after an account exists, and prints the generated MCP secret exactly once. Save it immediately. The secret is only hashed in D1. Configure the URL above as a remote MCP server in Claude. The endpoint supports `initialize`, `tools/list`, `tools/call`, and `ping`.

If the one-time output was lost, rotate the secret after verifying the owner password:

```bash
uv run python scripts/rotate_mcp_secret.py --remote --email owner@example.com
```

Rotation invalidates the previous MCP secret and prints only the replacement once.

Available tools:

- `create_invoice`
- `list_invoices`
- `get_replies`
- `update_followups`
- `mark_paid`

All tool calls are account-scoped and rate-limited.

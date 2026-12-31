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

The account secret is returned once by `create_account()` and only its hash is stored in D1. Configure that URL as a remote MCP server in Claude. The endpoint supports `initialize`, `tools/list`, `tools/call`, and `ping`.

Available tools:

- `create_invoice`
- `list_invoices`
- `get_replies`
- `update_followups`
- `mark_paid`

All tool calls are account-scoped and rate-limited.

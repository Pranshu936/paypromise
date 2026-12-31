# PayPromise

PayPromise is a Cloudflare Python Worker backed by D1.

## Self-serve installation

For a fresh deployment, use the interactive installer on macOS or Linux. Each user gets a separate Cloudflare Worker, D1 database, owner account, MCP secret, and configuration:

```bash
git clone https://github.com/YOUR_ACCOUNT/paypromise.git
cd paypromise
bash scripts/setup.sh
```

The installer checks local prerequisites, opens `wrangler login`, creates a new D1 database, applies migrations, provisions the first owner atomically, optionally configures Resend, deploys the Worker, and prints the dashboard and Claude MCP URL formats. The MCP secret is printed only by the bootstrap step; save it immediately and do not commit it.

The installer starts from [wrangler.example.jsonc](./wrangler.example.jsonc) and creates a private `wrangler.jsonc` for that deployment. If a clone includes an existing `wrangler.jsonc`, the installer asks before replacing it and saves a timestamped backup first.

Prerequisites:

- Node.js and `npx`
- `uv`
- A Cloudflare account
- A Resend account only if real email delivery is needed

After setup, add the printed MCP URL as a custom connector in Claude and ask: `List my PayPromise invoices.`

For testing without a domain, Resend can use `onboarding@resend.dev` as `FROM_ADDRESS`, but delivery is restricted to the email address belonging to the Resend account. Production sending requires a verified domain.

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

## Public payment page and client replies

After an owner approves an invoice, the client page is available at:

```text
https://YOUR_WORKER_DOMAIN/p/INVOICE_ID
```

The page shows the invoice, a UPI QR code when `UPI_ID` is configured, and forms for a promised payment date, a problem, or a payment claim. The reminder footer links to `/stop/INVOICE_ID`; that action pauses future reminders and records a client event. The invoice UUID is the public capability in these links, so only send the link to the intended client.

## Resend email delivery

The scheduled handler uses Resend's API and an idempotency key for each follow-up. Configure production values as Worker secrets:

```bash
npx wrangler secret put RESEND_API_KEY
npx wrangler secret put FROM_ADDRESS
npx wrangler secret put REPLY_TO_EMAIL
npx wrangler secret put BUSINESS_NAME
npx wrangler secret put PUBLIC_BASE_URL
npx wrangler secret put UPI_ID
```

`FROM_ADDRESS` must be an address from a verified Resend sending domain. `PUBLIC_BASE_URL` must be the HTTPS origin clients can open, for example `https://paypromise-python.93-6pranshukumar.workers.dev`. Do not put the Resend API key in this repository. If `RESEND_API_KEY` is absent, the scheduler stays in dry-run mode and does not mark a reminder sent.

## Scheduled reminders

The Worker is configured with `*/15 * * * *` in `wrangler.jsonc`. It processes at most one due email per account per invocation, preserving the existing account isolation and duplicate-send claim logic.

Test the scheduled handler locally:

```bash
npx wrangler dev --test-scheduled
curl "http://localhost:8787/cdn-cgi/local/scheduled?cron=*+*+*+*+*"
```

Deploy the Worker and its cron trigger only after configuring the secrets:

```bash
npx wrangler deploy
```

## End-to-end smoke test

1. Create an invoice through Claude MCP with `create_invoice`.
2. Open the owner dashboard, edit if needed, and click **Start**.
3. Open `https://YOUR_WORKER_DOMAIN/p/INVOICE_ID` and verify the amount, UPI QR, and reply forms.
4. Submit a promise, problem, and payment claim from separate test invoices; verify each event in Claude with `get_replies`.
5. Use **Stop future reminders** and verify the invoice is paused in the dashboard.
6. With a verified client email and Resend configured, wait for the next 15-minute trigger and confirm the email arrives once. Confirm the follow-up shows `sent` in the dashboard.
7. Create a second owner only in a separate test D1 database or environment; the production bootstrap command intentionally refuses a second initial owner.

The complete local suite covers workflow behavior, public payment/reply rendering, secret bootstrap/rotation, MCP behavior, and cross-account isolation:

```bash
uv run python -m unittest discover -s python_tests -v
```

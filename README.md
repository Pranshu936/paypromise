# PayPromise

PayPromise is a secure, Claude-controlled invoice and payment-reminder service for small businesses. It creates invoices through Claude MCP, lets the owner review and approve reminders, gives the client a public payment page with UPI support, and records client replies back into the owner workspace.

PayPromise runs as a **Cloudflare Python Worker** with **Cloudflare D1** for persistence. Each installation has its own Worker, database, owner account, MCP secret, UPI configuration, and email configuration.

## What it does

- Create draft invoices from Claude.
- Review and edit invoices in the owner dashboard.
- Approve, pause, resume, cancel, and mark invoices paid.
- Schedule reminders relative to the due date.
- Send reminders through Resend with idempotency keys.
- Give each invoice a public payment page.
- Generate a UPI payment URI and QR code.
- Let clients promise a payment date, report a problem, or claim payment.
- Let clients stop future reminders.
- Show client replies in the owner dashboard and through Claude.
- Keep every owner account's invoices, events, and reminders isolated.
- Run reminders every 15 minutes through a Cloudflare Cron Trigger.

## Product flow

```mermaid
flowchart TD
    A[Owner installs PayPromise] --> B[Cloudflare Worker + D1]
    B --> C[One-time owner bootstrap]
    C --> D[Claude custom MCP connector]
    D --> E[Claude creates draft invoice]
    E --> F[Owner opens dashboard]
    F --> G[Owner edits and clicks Start]
    G --> H[15-minute scheduled Worker]
    H --> I[Account-scoped reminder claim]
    I --> J[Resend email with idempotency key]
    J --> K[Client opens public invoice page]
    K --> L[UPI QR or payment instructions]
    K --> M[Promise, problem, paid, or stop reminders]
    M --> N[Account-scoped client event]
    N --> O[Dashboard Client updates + Claude get_replies]
```

## Architecture

```text
Claude
  │ Streamable HTTP JSON-RPC + MCP secret
  ▼
Cloudflare Worker (Python)
  ├── /mcp/{secret}       MCP JSON-RPC tools
  ├── /login              Owner session login
  ├── /dashboard          Owner dashboard and CSRF-protected actions
  ├── /p/{invoice_id}     Public invoice/payment page
  ├── /stop/{invoice_id}  Client reminder opt-out
  └── scheduled()         Every 15 minutes
          │
          ├── Cloudflare D1: accounts, invoices, followups, events, sessions
          └── Resend API: idempotent reminder delivery
```

## Fresh installation

### Prerequisites

- A Cloudflare account.
- Node.js with `npx`.
- [`uv`](https://docs.astral.sh/uv/).
- A Resend account if real emails are required.
- A verified sending domain for production email delivery.

### One-command setup

Clone the repository and run the interactive installer:

```bash
git clone https://github.com/YOUR_ACCOUNT/paypromise.git
cd paypromise
bash scripts/setup.sh
```

The installer:

1. Checks Node.js, `npx`, and `uv`.
2. Creates a private local `wrangler.jsonc` from [wrangler.example.jsonc](./wrangler.example.jsonc).
3. Runs `wrangler login`.
4. Creates a new isolated D1 database.
5. Applies all migrations.
6. Prompts for the first owner email and password.
7. Generates and displays the MCP secret once.
8. Prompts for business name, reply-to email, and UPI ID.
9. Optionally configures Resend.
10. Deploys the Worker.
11. Discovers the Worker URL and redeploys with `PUBLIC_BASE_URL`.
12. Prints the dashboard and Claude MCP URL formats.

The installer never creates a public registration endpoint. The first owner is created through the CLI and the bootstrap gate refuses duplicate initial provisioning.

If a local `wrangler.jsonc` already exists, the installer asks before replacing it and saves a timestamped backup first.

## Manual installation

Use the manual flow when you already have a Worker or D1 database:

```bash
npx wrangler login
npx wrangler d1 create paypromise-db --binding DB --update-config
npx wrangler d1 migrations apply paypromise-db --remote
uv run python scripts/bootstrap_owner.py --remote --database paypromise-db --email owner@example.com
```

The bootstrap command prompts for the owner password twice and prints the generated MCP secret once. Save it immediately. Only the hash is stored in D1.

To rotate a lost or compromised MCP secret:

```bash
uv run python scripts/rotate_mcp_secret.py \
  --remote \
  --database paypromise-db \
  --email owner@example.com
```

Rotation invalidates the old secret and prints the replacement once.

## Configuration and secrets

Secrets are stored in Cloudflare Worker secrets, not in Git:

```bash
npx wrangler secret put RESEND_API_KEY
npx wrangler secret put FROM_ADDRESS
npx wrangler secret put REPLY_TO_EMAIL
npx wrangler secret put BUSINESS_NAME
npx wrangler secret put PUBLIC_BASE_URL
npx wrangler secret put UPI_ID
npx wrangler secret put QR_PROVIDER_URL  # optional; defaults to QuickChart
```

| Name | Required | Example | Purpose |
|---|---:|---|---|
| `RESEND_API_KEY` | For real email | `re_...` | Resend API key with sending access |
| `FROM_ADDRESS` | For real email | `billing@yourdomain.com` | Sender address |
| `REPLY_TO_EMAIL` | Yes for real email | `owner@yourdomain.com` | Reply-to address |
| `BUSINESS_NAME` | Recommended | `Pranshu Consulting` | Brand name in pages and emails |
| `PUBLIC_BASE_URL` | For reminders | `https://your-worker.workers.dev` | Base URL used in email links |
| `UPI_ID` | Optional | `business@oksbi` | UPI payment address for QR generation |

### Testing without a domain

For development only, Resend can use:

```text
FROM_ADDRESS=onboarding@resend.dev
```

With this sender, use the same email address that owns the Resend account as the invoice `client_email`. Resend restricts this testing sender and it is not suitable for sending to arbitrary clients.

For production, add and verify a domain in Resend, then use an address on that domain as `FROM_ADDRESS`.

If `RESEND_API_KEY` is absent, the scheduled worker stays in dry-run mode and does not mark reminders as sent.

## Deploying and updating

Deploy the current local code and cron configuration:

```bash
npx wrangler deploy
```

Apply new migrations to the configured database by name:

```bash
npx wrangler d1 migrations apply paypromise-db --remote
```

The current migration sequence is:

| Migration | Purpose |
|---|---|
| `0001_business.sql` | Invoices, follow-ups, events, and business settings |
| `0002_security.sql` | Accounts, sessions, rate limits, and account IDs |
| `0003_backfill_scoped_rows.sql` | Backfills legacy follow-ups/events from their invoice account |
| `0004_delivery_and_token_indexes.sql` | Adds reminder retry state and efficient MCP token lookup |

## Claude integration

After deployment, your MCP endpoint is:

```text
https://YOUR_WORKER_DOMAIN/mcp/YOUR_MCP_SECRET
```

In Claude:

1. Open **Settings → Connectors**.
2. Select **Add custom connector**.
3. Name it `PayPromise`.
4. Paste the MCP URL.
5. Save and authorize it.
6. Ask Claude: `List my PayPromise invoices.`

Keep the MCP secret private. It grants access to the owner account represented by that URL.

### Recommended Claude prompts

Create a draft invoice:

```text
Create a PayPromise invoice for:

Client name: Email Test Client
Client email: client@example.com
Amount: 1000.00 INR
Due date: 2027-01-15
Description: Website design milestone

Leave it as a draft and return the invoice ID.
```

List invoices:

```text
List all my PayPromise invoices, including their status and amount.
```

Read client replies:

```text
Show all client replies for invoice INVOICE_ID.
```

Update reminders on a draft:

```text
Replace the reminder sequence for invoice INVOICE_ID with reminders at -3, 0, 3, 7, and 14 days from the due date. Keep each message concise and professional, and leave the invoice as a draft for owner review.
```

Mark paid:

```text
Mark invoice INVOICE_ID as paid. Note: UTR verified by owner.
```

Claude creates drafts and reads account data. The owner still approves reminders in the dashboard.

## Owner dashboard workflow

Open:

```text
https://YOUR_WORKER_DOMAIN/dashboard
```

1. Sign in with the bootstrap owner email and password.
2. Open the invoice number.
3. Review invoice information.
4. Edit reminder subjects and messages if needed.
5. Click **Save messages for review**.
6. Click **Start** to activate reminders.
7. Use **Pause**, **Resume**, **Paid**, or **Cancel** as needed.
8. Review **Client updates** for public replies.
9. Review **Activity** for the full audit timeline.

## Client payment workflow

Each active invoice has a public page:

```text
https://YOUR_WORKER_DOMAIN/p/INVOICE_ID
```

The client can:

- View the invoice amount and due date.
- Scan the UPI QR code when `UPI_ID` is configured.
- Submit a promised payment date.
- Report a problem or question.
- Claim that payment was made.
- Stop future reminders.

Typing into a form does not submit it. The client must click **Promise payment**, **Send problem**, or **I paid**. A successful submission produces a `POST /p/INVOICE_ID/reply` request and appears in the owner dashboard’s **Client updates** section and Claude’s `get_replies` tool.

## HTTP endpoints and responses

### Health and root

| Method | Path | Auth | Response |
|---|---|---|---|
| `GET` | `/health` | None | JSON health response |
| `GET` | `/` | None | Plain-text service response |

Example:

```bash
curl -i https://YOUR_WORKER_DOMAIN/health
```

Response:

```json
{"service":"paypromise-python","status":"ok"}
```

### Owner authentication

| Method | Path | Auth | Response |
|---|---|---|---|
| `GET` | `/login` | None | HTML login form |
| `POST` | `/login` | None | `302 /dashboard` plus secure session cookie, or `401` HTML error |

The session cookie is `HttpOnly`, `Secure`, and `SameSite=Lax`.

### Dashboard

| Method | Path | Auth | Response |
|---|---|---|---|
| `GET` | `/dashboard` | Owner session | HTML invoice dashboard |
| `GET` | `/dashboard/INVOICE_ID` | Owner session | HTML invoice editor and activity |
| `POST` | `/dashboard/INVOICE_ID/edit` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/followups` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/start` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/pause` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/resume` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/paid` | Owner session + CSRF | `302` back to invoice |
| `POST` | `/dashboard/INVOICE_ID/cancel` | Owner session + CSRF | `302` back to invoice |

### Public invoice pages

| Method | Path | Auth | Response |
|---|---|---|---|
| `GET` | `/p/INVOICE_ID` | Unauthenticated invoice capability | HTML public invoice/payment page |
| `POST` | `/p/INVOICE_ID/reply` | Unauthenticated invoice capability | HTML page with success message |
| `GET` | `/p/INVOICE_ID/reply` | None | `302` to `/p/INVOICE_ID` |
| `GET` | `/stop/INVOICE_ID` | Unauthenticated invoice capability | HTML confirmation page |
| `POST` | `/stop/INVOICE_ID` | Unauthenticated invoice capability | HTML page confirming reminders stopped |

Reply form fields:

```text
kind=promise  note=YYYY-MM-DD
kind=dispute  note=description of the problem
kind=paid     note=optional payment reference
```

### MCP endpoint

| Method | Path | Auth | Response |
|---|---|---|---|
| `POST` | `/mcp/MCP_SECRET` | Secret in URL | JSON-RPC 2.0 response |

Supported MCP methods:

- `initialize`
- `ping`
- `tools/list`
- `tools/call`
- `notifications/initialized`

Example initialize request:

```bash
curl -sS -X POST "$MCP_URL" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
```

Example tool call:

```bash
curl -sS -X POST "$MCP_URL" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_invoices","arguments":{}}}'
```

MCP tool errors are returned inside the JSON-RPC result with `isError: true`. Unauthorized secrets return `401`; rate-limit failures return `429`.

### Scheduled handler

The Worker has a `*/15 * * * *` Cron Trigger. The scheduled handler:

1. Loads enabled accounts.
2. Finds due reminders using account-scoped queries.
3. Claims each reminder atomically.
4. Sends through Resend with `paypromise/{followup_id}` as the idempotency key.
5. Marks the reminder sent or failed.
6. Records a system event.

## Data model

- `accounts`: owner email, password hash, MCP secret hash, disabled flag.
- `sessions`: hashed session and CSRF tokens with expiry.
- `rate_limits`: durable login and MCP request buckets.
- `invoices`: account-scoped invoice data and lifecycle status.
- `followups`: account-scoped scheduled reminder steps and delivery state.
- `events`: account-scoped audit and client activity timeline.
- `business_settings`: optional legacy settings row; Worker secrets are the preferred deployment configuration.

## Security model

- Passwords use PBKDF2-HMAC-SHA256 hashes.
- MCP secrets are high-entropy random values and only their hashes are stored.
- Bootstrap uses a conditional first-row insert to prevent concurrent duplicate owners.
- Login creates expiring secure sessions.
- Dashboard mutations require CSRF verification.
- Login and MCP requests are rate-limited.
- Public client mutations are rate-limited per IP and invoice.
- Failed reminders return to the queue with exponential backoff.
- Owner reads and writes require `account_id` scope.
- Public invoice links are unguessable UUID capabilities and should only be sent to the intended client.
- Client events written through public links are assigned to the invoice’s owning account.
- Resend sends use an idempotency key per follow-up to prevent duplicate delivery.
- The application has no unauthenticated public account-registration endpoint.

## Repository structure

```text
paypromise/
├── migrations/
│   ├── 0001_business.sql          # Core invoice tables
│   ├── 0002_security.sql          # Accounts, sessions, rate limits, account IDs
│   ├── 0003_backfill_scoped_rows.sql
│   └── 0004_delivery_and_token_indexes.sql
├── python_tests/
│   └── test_workflow.py           # Workflow, security, MCP, UI, and isolation tests
├── scripts/
│   ├── setup.sh                   # Fresh Cloudflare installation wizard
│   ├── bootstrap_owner.py         # One-time owner provisioning
│   └── rotate_mcp_secret.py       # Secret rotation
├── src/
│   ├── entry.py                   # Worker routes and scheduled handler
│   ├── dashboard.py               # Owner HTML, design system, actions
│   ├── public.py                  # Client invoice/payment HTML
│   ├── mcp.py                     # JSON-RPC MCP protocol surface
│   ├── tool_logic.py              # MCP business operations
│   ├── store.py                   # D1 adapter and account-scoped persistence
│   ├── security.py                # Hashing, sessions, CSRF, rate limits
│   ├── domain.py                  # Invoice and reminder rules
│   ├── scheduler.py               # Claims and processes due reminders
│   ├── emailer.py                 # Resend payload and idempotent delivery
│   └── bootstrap.py               # First-owner wrapper
├── pyproject.toml                 # Python project and workers-py dependency
├── uv.lock                        # Python dependency lock file
├── wrangler.example.jsonc         # Safe config template committed to Git
├── wrangler.jsonc                 # Local deployment config; ignored by Git
└── README.md
```

## Testing

Run the full local suite:

```bash
uv run python -m unittest discover -s python_tests -v
```

The suite covers:

- Money and date validation.
- Invoice lifecycle behavior.
- Late-start reminder scheduling.
- Promise expiry.
- Resend provider idempotency behavior through a fake provider.
- Dashboard and public-page rendering.
- Public client replies and stop reminders.
- MCP JSON-RPC initialization and tools.
- Bootstrap uniqueness and concurrent bootstrap attempts.
- Password and MCP secret hashing.
- Secret rotation.
- Cross-account read/write isolation.
- Account-scoped public reply visibility.

Validate the setup shell script before committing:

```bash
bash -n scripts/setup.sh
```

## Local scheduled testing

Start Wrangler's scheduled test server:

```bash
npx wrangler dev --test-scheduled
```

In another terminal:

```bash
curl "http://localhost:8787/cdn-cgi/local/scheduled?cron=*+*+*+*+*"
```

## Observability and troubleshooting

Watch production Worker logs:

```bash
npx wrangler tail paypromise-python --format pretty
```

### No client reply appears

Confirm all of the following:

1. The client clicked a submit button, not only typed into a field.
2. Tail contains `POST /p/INVOICE_ID/reply - Ok`.
3. The latest code has been deployed.
4. The migration backfill has been applied:

   ```bash
   npx wrangler d1 migrations apply paypromise-db --remote
   ```

5. Refresh the invoice dashboard and check **Client updates**.
6. Ask Claude to call `get_replies` for the exact invoice ID.

### Scheduled Worker reports `env.DB` is missing

Deploy the latest code. The Python scheduled handler uses the WorkerEntrypoint environment fallback required by deployed cron invocations:

```bash
npx wrangler deploy
```

### Email does not arrive

- Confirm `RESEND_API_KEY` exists with `npx wrangler secret list`.
- Confirm `FROM_ADDRESS` is verified by Resend.
- For no-domain testing, use `onboarding@resend.dev` and send to the Resend account email.
- Confirm `PUBLIC_BASE_URL` is the deployed HTTPS origin.
- Ensure the invoice is active and due.
- Check Resend Logs and `wrangler tail`.
- Remember the cron runs every 15 minutes.

### Worker returns 1102

Use `wrangler tail` to find the traceback. A resource-limit error is usually caused by the specific scheduled or public route operation shown in the trace. Deploy the current tested source before investigating an older Worker version.

## GitHub hygiene

Commit the following:

- `src/`
- `migrations/`
- `scripts/`
- `python_tests/`
- `README.md`
- `.gitignore`
- `pyproject.toml`
- `uv.lock`
- `wrangler.example.jsonc`

Do not commit:

- `wrangler.jsonc` containing a personal D1 binding.
- API keys, MCP secrets, passwords, or `.env` files.
- `.wrangler/` state.
- Virtual environments or Python caches.
- `python_modules/` generated support files.
- Personal screenshots, logs, or temporary exports.

If `wrangler.jsonc` was previously tracked, remove it from Git's index while keeping your local file:

```bash
git rm --cached wrangler.jsonc
git add .gitignore wrangler.example.jsonc
```

Then commit and push:

```bash
git add README.md .gitignore src migrations scripts python_tests pyproject.toml uv.lock wrangler.example.jsonc
git commit -m "Document PayPromise setup and architecture"
git push
```

## Production checklist

- [ ] Cloudflare account is logged in.
- [ ] D1 migrations are applied remotely.
- [ ] First owner was bootstrapped once.
- [ ] MCP secret was saved securely.
- [ ] `PUBLIC_BASE_URL` points to the deployed HTTPS Worker.
- [ ] UPI ID was verified with a small test payment flow.
- [ ] Resend API key is configured.
- [ ] Sender domain is verified, or testing sender restrictions are understood.
- [ ] A draft invoice was created through Claude.
- [ ] Owner approved reminders in the dashboard.
- [ ] Public payment page loads.
- [ ] A client reply appears in **Client updates** and `get_replies`.
- [ ] Stop reminders works.
- [ ] A real reminder was observed in Resend Logs.
- [ ] The Worker tail shows no scheduled exceptions.
- [ ] Final changes are committed and pushed to GitHub.

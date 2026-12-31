# PayPromise

PayPromise is a Cloudflare Python Worker for creating invoices, sending payment reminders, and collecting client updates.

```mermaid
flowchart LR
    Owner[Owner] -->|Dashboard / MCP| Worker[Cloudflare Python Worker]
    Client[Client] -->|Public invoice link| Worker
    Worker --> D1[(Cloudflare D1)]
    Worker --> Resend[Resend email API]
    Worker --> UPI[UPI payment URI / QR]
    Cron[15-minute Cron Trigger] --> Worker
```

## What it does

- Create draft invoices through the dashboard or MCP.
- Configure reminder messages before sending them.
- Send reminders through Resend.
- Show clients a public invoice page with UPI payment details.
- Accept client replies: promise to pay, dispute, or payment claim.
- Pause reminders from a client link.
- Track invoice events and reminder delivery state.

## Main flow

```mermaid
flowchart TD
    A[Create invoice] --> B[Draft]
    B --> C{Owner approves?}
    C -->|No| B
    C -->|Yes| D[Active]
    D --> E{Reminder is due}
    E --> F[Claim reminder]
    F --> G[Send through Resend]
    G --> H{Delivery result}
    H -->|Success| I[Mark sent]
    H -->|Temporary failure| J[Retry with backoff]
    J --> E
    D --> K{Client response}
    K -->|Promise| L[Promised]
    K -->|Problem| M[Disputed]
    K -->|Paid| N[Payment claimed]
    L -->|Promise date passes| D
    M -->|Owner resumes| D
    N -->|Owner confirms| O[Paid]
    D -->|Owner cancels| P[Cancelled]
```

## Routes

| Route | Method | Purpose |
|---|---:|---|
| `/` | GET | Basic service response |
| `/health` | GET | Health status |
| `/login` | GET/POST | Owner login |
| `/dashboard` | GET | Invoice dashboard |
| `/dashboard/{invoice_id}` | GET/POST | Invoice details and owner actions |
| `/p/{invoice_id}` | GET | Public invoice page |
| `/p/{invoice_id}/reply` | POST | Client update |
| `/stop/{invoice_id}` | GET/POST | View or stop future reminders |
| `/mcp/{secret}` | POST | MCP JSON-RPC endpoint |

## MCP tools

The MCP endpoint exposes:

- `create_invoice`
- `list_invoices`
- `get_replies`
- `update_followups`
- `mark_paid`

Example:

```bash
curl -sS -X POST "$MCP_URL" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The MCP secret is a bearer credential. Keep the URL private.

## Deployment

Requirements:

- Node.js and `npx`
- `uv`
- A Cloudflare account

Run the setup wizard:

```bash
bash scripts/setup.sh
```

The wizard:

```mermaid
flowchart TD
    A[Run setup.sh] --> B[Create local Wrangler config]
    B --> C[Create D1 database]
    C --> D[Apply migrations]
    D --> E[Create first owner]
    E --> F[Configure Worker secrets]
    F --> G[Deploy Worker]
    G --> H[Set public URL]
    H --> I[Redeploy]
```

Manual migration command:

```bash
npx wrangler d1 migrations apply paypromise-db --remote
```

Deploy:

```bash
npx wrangler deploy
```

## Configuration

Secrets are stored in Cloudflare, not in Git.

| Secret | Required | Purpose |
|---|---:|---|
| `BUSINESS_NAME` | Yes | Name shown to clients |
| `REPLY_TO_EMAIL` | Yes | Reply-to address for reminders |
| `PUBLIC_BASE_URL` | Yes | Public Worker URL used in links |
| `RESEND_API_KEY` | For email | Resend authentication |
| `FROM_ADDRESS` | For email | Verified sender address |
| `UPI_ID` | No | UPI payment address |
| `QR_PROVIDER_URL` | No | QR provider endpoint; defaults to QuickChart |
| `DRY_RUN` | No | Set to `true` to preview instead of sending |

Example:

```bash
npx wrangler secret put BUSINESS_NAME
npx wrangler secret put REPLY_TO_EMAIL
npx wrangler secret put PUBLIC_BASE_URL
npx wrangler secret put RESEND_API_KEY
npx wrangler secret put FROM_ADDRESS
npx wrangler secret put UPI_ID
```

## Reminder processing

```mermaid
sequenceDiagram
    participant C as Cron
    participant W as Worker
    participant DB as D1
    participant R as Resend

    C->>W: Invoke every 15 minutes
    W->>DB: Find due pending reminders
    W->>DB: Atomically claim one reminder
    W->>R: Send with idempotency key
    alt Sent
        R-->>W: Message ID
        W->>DB: Mark sent and record event
    else Failed
        R-->>W: Error
        W->>DB: Return to pending queue
        W->>DB: Store attempts and next retry time
    end
```

Each reminder uses `paypromise/{followup_id}` as its Resend idempotency key.

## Security model

- Owner passwords, sessions, CSRF tokens, and MCP secrets are stored as hashes.
- Dashboard mutations require CSRF validation.
- Sessions expire after 14 days.
- Login, MCP, and public client mutations are rate-limited.
- Owner data is scoped by `account_id`.
- Public invoice IDs act as unguessable capabilities.
- MCP lookup uses a non-secret key before verifying the full hash.
- Failed reminder delivery retries with exponential backoff.
- There is no public account-registration endpoint.

## Database

```mermaid
erDiagram
    ACCOUNTS ||--o{ SESSIONS : has
    ACCOUNTS ||--o{ INVOICES : owns
    INVOICES ||--o{ FOLLOWUPS : schedules
    INVOICES ||--o{ EVENTS : records
    ACCOUNTS ||--o{ RATE_LIMITS : uses

    ACCOUNTS {
        text id PK
        text email
        text password_hash
        text mcp_token_hash
        text mcp_token_key
        boolean disabled
    }
    INVOICES {
        text id PK
        text account_id FK
        text number
        integer amount_paise
        text status
        text due_date
        boolean paused
    }
    FOLLOWUPS {
        text id PK
        text invoice_id FK
        integer offset_days
        text state
        integer attempts
        text next_attempt_at
    }
    EVENTS {
        text id PK
        text invoice_id FK
        text actor
        text note
    }
```

Migrations are in [`migrations/`](./migrations/):

1. `0001_business.sql` — invoices, follow-ups, events, settings
2. `0002_security.sql` — accounts, sessions, rate limits, account scoping
3. `0003_backfill_scoped_rows.sql` — backfills account IDs on related rows
4. `0004_delivery_and_token_indexes.sql` — retry state and MCP lookup keys

## Secret rotation

Rotate the MCP secret after suspected exposure:

```bash
uv run python scripts/rotate_mcp_secret.py \
  --remote \
  --email owner@example.com \
  --database paypromise-db
```

The old secret stops working immediately.

## Project layout

```text
src/
├── entry.py       Worker routes and scheduled handler
├── dashboard.py   Owner HTML and actions
├── public.py      Public invoice page
├── mcp.py         MCP JSON-RPC adapter
├── tool_logic.py  MCP business operations
├── store.py       D1 persistence and account scoping
├── security.py    Authentication, sessions, CSRF, rate limits
├── domain.py      Invoice and reminder rules
├── scheduler.py   Reminder claiming and delivery
└── emailer.py     Resend payloads and idempotency

migrations/        D1 schema migrations
scripts/           Deployment and secret-management scripts
wrangler.example.jsonc
pyproject.toml
```

## Operational notes

- Apply migrations before deploying code that depends on them.
- Keep `wrangler.jsonc`, secrets, `.env` files, and `.wrangler/` out of Git.
- Set `PUBLIC_BASE_URL` to the HTTPS Worker URL.
- Verify the Resend sender before enabling real delivery.
- Set `DRY_RUN=true` while configuring the first deployment.


<img width="1470" height="956" alt="Screenshot 2027-01-01 at 12 00 03 AM" src="https://github.com/user-attachments/assets/77e20a8e-1c74-4f95-a5ba-6784cce062f5" />
<img width="1470" height="956" alt="Screenshot 2026-12-31 at 11 59 01 PM" src="https://github.com/user-attachments/assets/5a5b84ea-d8b5-46e5-bad0-5cec4fa9c799" />
<img width="1470" height="956" alt="Screenshot 2026-12-31 at 11 58 56 PM" src="https://github.com/user-attachments/assets/ee46aa82-143c-418e-8e4d-3517ab687713" />
<img width="1470" height="956" alt="Screenshot 2026-12-31 at 11 58 51 PM" src="https://github.com/user-attachments/assets/b6875ded-6a67-4cc3-8b61-6c6c4bbcc1a9" />
<img width="1470" height="956" alt="Screenshot 2026-12-31 at 11 58 37 PM" src="https://github.com/user-attachments/assets/c07e8897-06f9-4457-a639-43e7a84755e0" />
<img width="1470" height="956" alt="Screenshot 2026-12-31 at 11 58 01 PM" src="https://github.com/user-attachments/assets/782d7243-d768-4cce-b4d1-900ac3917e0c" />

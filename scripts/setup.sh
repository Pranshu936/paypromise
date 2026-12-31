#!/usr/bin/env bash
set -euo pipefail

# Interactive first-time setup for a fresh PayPromise Cloudflare deployment.
# This script never prints or stores the generated MCP secret itself; the
# bootstrap command prints it once, exactly as required by the security model.

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

fail() {
  printf 'Setup failed: %s\n' "$1" >&2
  exit 1
}

command -v node >/dev/null 2>&1 || fail 'Node.js is required.'
command -v npx >/dev/null 2>&1 || fail 'npx is required.'
command -v uv >/dev/null 2>&1 || fail 'uv is required. Install it from https://docs.astral.sh/uv/.'

if [ -e wrangler.jsonc ]; then
  read -r -p 'Existing wrangler.jsonc found. Replace it with a fresh setup config? [y/N]: ' REPLACE_CONFIG
  [[ "$REPLACE_CONFIG" =~ ^[Yy]$ ]] || fail 'Existing wrangler.jsonc was kept. No setup changes were made.'
  BACKUP_FILE="wrangler.jsonc.backup.$(date +%Y%m%d%H%M%S)"
  cp wrangler.jsonc "$BACKUP_FILE"
  printf 'Existing config backed up to %s\n' "$BACKUP_FILE"
fi
cp wrangler.example.jsonc wrangler.jsonc

read -r -p 'Worker name [paypromise]: ' WORKER_NAME
WORKER_NAME="${WORKER_NAME:-paypromise}"
case "$WORKER_NAME" in
  (*[!a-z0-9-]*|'') fail 'Worker name must contain only lowercase letters, numbers, and hyphens.' ;;
esac
perl -0pi -e "s/\"name\": \"paypromise\"/\"name\": \"$WORKER_NAME\"/" wrangler.jsonc

read -r -p 'D1 database name [paypromise-db]: ' DATABASE_NAME
DATABASE_NAME="${DATABASE_NAME:-paypromise-db}"

printf '\nOpening Cloudflare login...\n'
npx wrangler login
printf '\nCreating the isolated D1 database...\n'
npx wrangler d1 create "$DATABASE_NAME" --binding DB --update-config

DATABASE_ID="$(node -e 'const fs=require("fs"); const c=JSON.parse(fs.readFileSync("wrangler.jsonc","utf8")); const d=(c.d1_databases||[]).find(x=>x.binding==="DB"); if(!d||!d.database_id) process.exit(1); process.stdout.write(d.database_id)')" \
  || fail 'Could not read the D1 database ID from wrangler.jsonc.'

printf '\nApplying D1 migrations...\n'
npx wrangler d1 migrations apply "$DATABASE_ID" --remote

read -r -p 'Owner email: ' OWNER_EMAIL
[ -n "$OWNER_EMAIL" ] || fail 'Owner email is required.'

printf '\nCreating the first owner account. Save the MCP secret shown once.\n'
uv run python scripts/bootstrap_owner.py --remote --database "$DATABASE_NAME" --email "$OWNER_EMAIL"

put_secret() {
  local name="$1"
  local value="$2"
  printf '%s' "$value" | npx wrangler secret put "$name" >/dev/null
}

read -r -p 'Business name [PayPromise]: ' BUSINESS_NAME
BUSINESS_NAME="${BUSINESS_NAME:-PayPromise}"
read -r -p 'Reply-to email (your email): ' REPLY_TO_EMAIL
[ -n "$REPLY_TO_EMAIL" ] || fail 'Reply-to email is required.'
read -r -p 'UPI ID (optional): ' UPI_ID
put_secret BUSINESS_NAME "$BUSINESS_NAME"
put_secret REPLY_TO_EMAIL "$REPLY_TO_EMAIL"
[ -z "$UPI_ID" ] || put_secret UPI_ID "$UPI_ID"

read -r -p 'Configure Resend now? [y/N]: ' CONFIGURE_RESEND
if [[ "$CONFIGURE_RESEND" =~ ^[Yy]$ ]]; then
  read -r -s -p 'Resend API key (hidden): ' RESEND_API_KEY
  printf '\n'
  [ -n "$RESEND_API_KEY" ] || fail 'Resend API key is required when Resend setup is selected.'
  read -r -p 'From address [onboarding@resend.dev for testing]: ' FROM_ADDRESS
  FROM_ADDRESS="${FROM_ADDRESS:-onboarding@resend.dev}"
  put_secret RESEND_API_KEY "$RESEND_API_KEY"
  put_secret FROM_ADDRESS "$FROM_ADDRESS"
fi

printf '\nDeploying the Worker once to discover its public URL...\n'
DEPLOY_OUTPUT="$(npx wrangler deploy 2>&1)" || { printf '%s\n' "$DEPLOY_OUTPUT"; exit 1; }
printf '%s\n' "$DEPLOY_OUTPUT"
WORKER_URL="$(printf '%s\n' "$DEPLOY_OUTPUT" | sed -nE 's#.*(https://[^ ]+workers\.dev).*#\1#p' | tail -n 1 | sed 's/[[:punct:]]*$//')"
if [ -z "$WORKER_URL" ]; then
  read -r -p 'Enter the deployed HTTPS Worker URL: ' WORKER_URL
fi
case "$WORKER_URL" in
  (https://*) ;;
  (*) fail 'PUBLIC_BASE_URL must start with https://.' ;;
esac
put_secret PUBLIC_BASE_URL "$WORKER_URL"

printf '\nRedeploying with the public URL...\n'
npx wrangler deploy

printf '\nPayPromise setup complete.\n'
printf 'Dashboard: %s/dashboard\n' "$WORKER_URL"
printf 'Public invoice format: %s/p/INVOICE_ID\n' "$WORKER_URL"
printf 'Claude MCP format: %s/mcp/<paste-the-one-time-secret-shown-above>\n' "$WORKER_URL"
printf '\nAdd the MCP URL as a custom connector in Claude, then ask Claude: List my PayPromise invoices.\n'

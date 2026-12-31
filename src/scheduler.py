"""Process due reminders with database claims and provider idempotency keys."""
from datetime import datetime, timedelta
from domain import IST, ist_date, stamp, utc_now
from emailer import deliver_reminder


async def process_due(store, settings, resolve_links, now=None, provider=None):
    now = now or utc_now()
    db = store.db
    today, timestamp = ist_date(now), stamp(now)
    counts = dict(sent=0, failed=0, previewed=0)
    account_clause = ' AND account_id = ?' if store.account_id else ''
    account_arg = (store.account_id,) if store.account_id else ()
    expired = await db.all("SELECT id FROM invoices WHERE status = 'promised' AND promised_date < ?" + account_clause,
                           (today.isoformat(),) + account_arg)
    for row in expired:
        await db.batch([("UPDATE invoices SET status = 'active', promised_date = NULL WHERE id = ? AND status = 'promised' AND promised_date < ?" + account_clause,
                         (row['id'], today.isoformat()) + account_arg),
                        store.event(row['id'], 'system', 'Promise date passed; reminders resumed', now)])
    candidates = await db.all("SELECT f.id, f.invoice_id, f.attempts FROM followups f JOIN invoices i ON i.id = f.invoice_id WHERE f.state = 'pending' AND f.scheduled_at <= ? AND (f.next_attempt_at IS NULL OR f.next_attempt_at <= ?) AND i.status = 'active' AND i.paused = 0" + (' AND f.account_id = ? AND i.account_id = ?' if store.account_id else '') + " ORDER BY f.scheduled_at, f.id",
                              (timestamp, timestamp) + ((store.account_id, store.account_id) if store.account_id else ()))
    day_start = stamp(datetime.combine(today, datetime.min.time(), IST))
    three_days_ago = stamp(now - timedelta(days=3))
    for candidate in candidates:
        if store.account_id:
            claim_sql = """UPDATE followups SET state = 'sending', claimed_at = ? WHERE id = ? AND state = 'pending'
              AND account_id = ?
              AND EXISTS (SELECT 1 FROM invoices WHERE id = followups.invoice_id AND status = 'active' AND paused = 0
                AND account_id = ?)
              AND NOT EXISTS (SELECT 1 FROM followups other WHERE other.invoice_id = followups.invoice_id
                AND other.account_id = ?
                AND (other.state = 'sending' OR (other.state = 'sent' AND other.sent_at > ?)))
              AND (SELECT COUNT(*) FROM followups WHERE account_id = ?
                AND ((state = 'sending' AND claimed_at >= ?) OR (state = 'sent' AND sent_at >= ?))) < 20"""
            claim_args = (timestamp, candidate['id'], store.account_id, store.account_id, store.account_id,
                          three_days_ago, store.account_id, day_start, day_start)
        else:
            claim_sql = """UPDATE followups SET state = 'sending', claimed_at = ? WHERE id = ? AND state = 'pending'
              AND EXISTS (SELECT 1 FROM invoices WHERE id = followups.invoice_id AND status = 'active' AND paused = 0)
              AND NOT EXISTS (SELECT 1 FROM followups other WHERE other.invoice_id = followups.invoice_id
                AND (other.state = 'sending' OR (other.state = 'sent' AND other.sent_at > ?)))
              AND (SELECT COUNT(*) FROM followups
                WHERE (state = 'sending' AND claimed_at >= ?) OR (state = 'sent' AND sent_at >= ?)) < 20"""
            claim_args = (timestamp, candidate['id'], three_days_ago, day_start, day_start)
        claim = await db.run(claim_sql, claim_args)
        if not claim['meta']['changes']:
            continue
        try:
            invoice = await store.get(candidate['invoice_id'])
            step = next(s for s in invoice['followups'] if s['id'] == candidate['id'])
            result = await deliver_reminder(invoice, step, resolve_links(invoice['id']), settings, provider)
            if result['mode'] == 'dry_run':
                await db.run("UPDATE followups SET state = 'pending', claimed_at = NULL WHERE id = ? AND state = 'sending'" + account_clause, (step['id'],) + account_arg)
                counts['previewed'] += 1
                break
            await db.batch([("UPDATE followups SET state = 'sent', sent_at = ?, provider_message_id = ?, error = NULL WHERE id = ? AND state = 'sending'" + account_clause,
                             (timestamp, result['message_id'], step['id']) + account_arg),
                            store.event(invoice['id'], 'system', 'Reminder accepted by email provider', now)])
            counts['sent'] += 1
        except Exception as exc:
            attempts = int(candidate.get('attempts') or 0) + 1
            retry_minutes = min(24 * 60, 15 * (2 ** min(attempts - 1, 5)))
            retry_at = stamp(now + timedelta(minutes=retry_minutes))
            await db.run("UPDATE followups SET state = 'pending', attempts = ?, next_attempt_at = ?, error = ? WHERE id = ? AND state = 'sending'" + account_clause,
                         (attempts, retry_at, str(exc)[:1000], candidate['id']) + account_arg)
            counts['failed'] += 1
    return counts

"""Process due reminders with database claims and provider idempotency keys."""
from datetime import datetime, timedelta
from domain import IST, ist_date, stamp, utc_now
from emailer import deliver_reminder


async def process_due(store, settings, resolve_links, now=None, provider=None):
    now = now or utc_now()
    db = store.db
    today, timestamp = ist_date(now), stamp(now)
    counts = dict(sent=0, failed=0, previewed=0)
    expired = await db.all("SELECT id FROM invoices WHERE status = 'promised' AND promised_date < ?", (today.isoformat(),))
    for row in expired:
        await db.batch([("UPDATE invoices SET status = 'active', promised_date = NULL WHERE id = ? AND status = 'promised' AND promised_date < ?",
                         (row['id'], today.isoformat())),
                        store.event(row['id'], 'system', 'Promise date passed; reminders resumed', now)])
    candidates = await db.all("SELECT f.id, f.invoice_id FROM followups f JOIN invoices i ON i.id = f.invoice_id WHERE f.state = 'pending' AND f.scheduled_at <= ? AND i.status = 'active' AND i.paused = 0 ORDER BY f.scheduled_at, f.id", (timestamp,))
    day_start = stamp(datetime.combine(today, datetime.min.time(), IST))
    three_days_ago = stamp(now - timedelta(days=3))
    for candidate in candidates:
        claim = await db.run("""UPDATE followups SET state = 'sending', claimed_at = ? WHERE id = ? AND state = 'pending'
          AND EXISTS (SELECT 1 FROM invoices WHERE id = followups.invoice_id AND status = 'active' AND paused = 0)
          AND NOT EXISTS (SELECT 1 FROM followups other WHERE other.invoice_id = followups.invoice_id AND
            (other.state = 'sending' OR (other.state = 'sent' AND other.sent_at > ?)))
          AND (SELECT COUNT(*) FROM followups WHERE (state = 'sending' AND claimed_at >= ?) OR (state = 'sent' AND sent_at >= ?)) < 20""",
                             (timestamp, candidate['id'], three_days_ago, day_start, day_start))
        if not claim['meta']['changes']:
            continue
        try:
            invoice = await store.get(candidate['invoice_id'])
            step = next(s for s in invoice['followups'] if s['id'] == candidate['id'])
            result = await deliver_reminder(invoice, step, resolve_links(invoice['id']), settings, provider)
            if result['mode'] == 'dry_run':
                await db.run("UPDATE followups SET state = 'pending', claimed_at = NULL WHERE id = ? AND state = 'sending'", (step['id'],))
                counts['previewed'] += 1
                break
            await db.batch([("UPDATE followups SET state = 'sent', sent_at = ?, provider_message_id = ?, error = NULL WHERE id = ? AND state = 'sending'",
                             (timestamp, result['message_id'], step['id'])),
                            store.event(invoice['id'], 'system', 'Reminder accepted by email provider', now)])
            counts['sent'] += 1
        except Exception as exc:
            await db.run("UPDATE followups SET state = 'failed', error = ? WHERE id = ? AND state = 'sending'", (str(exc), candidate['id']))
            counts['failed'] += 1
    return counts

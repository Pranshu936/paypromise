"""Invoice rules shared by the Worker, scheduler and local tests."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
STATUSES = ('draft', 'active', 'promised', 'disputed', 'payment_claimed', 'paid', 'cancelled')
DEFAULT_OFFSETS = (-3, 0, 3, 7, 14)


def utc_now():
    return datetime.now(UTC)


def stamp(now):
    return now.astimezone(UTC).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def ist_date(now):
    return now.astimezone(IST).date()


def parse_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Enter a date in YYYY-MM-DD format.')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('Enter a valid calendar date.') from exc


def parse_rupees(value):
    text = str(value).strip()
    if not re.fullmatch(r'\d+(\.\d{1,2})?', text):
        raise ValueError('Enter a positive amount with up to two decimal places.')
    try:
        paise = int(Decimal(text) * 100)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError('Enter a valid amount.') from exc
    if not 0 < paise <= 9_007_199_254_740_991:
        raise ValueError('Enter a valid positive amount.')
    return paise


def format_money(paise):
    whole, fraction = divmod(paise, 100)
    digits = str(whole)
    tail, head = digits[-3:], digits[:-3]
    groups = []
    while head:
        groups.append(head[-2:])
        head = head[:-2]
    return '₹' + ','.join([*reversed(groups), tail]) + f'.{fraction:02d}'


def default_followups():
    lines = ('A quick note that your payment is coming up.', 'Your payment is due today.',
             'Our records show this payment is overdue. Please share an update.',
             'Please let us know when we can expect payment.',
             'Please review the outstanding invoice and let us know if there is a problem.')
    return [dict(offset_days=offset, subject='Payment reminder: {{invoice_number}}',
                 body='Hi {{client_name}},\n\n' + line + '\nInvoice {{invoice_number}}: {{amount}}, due {{due_date}}.\n\nView invoice: {{pay_link}}',
                 state='pending') for offset, line in zip(DEFAULT_OFFSETS, lines)]


def render_message(text, invoice, pay_link):
    values = dict(client_name=invoice['client_name'], amount=format_money(invoice['amount_paise']),
                  invoice_number=invoice['number'], due_date=invoice['due_date'], pay_link=pay_link)
    return re.sub(r'\{\{(client_name|amount|invoice_number|due_date|pay_link)\}\}',
                  lambda match: values[match.group(1)], text)


def days_late(invoice, now):
    return max(0, (ist_date(now) - parse_date(invoice['due_date'])).days)


def record(invoice, actor, note, now):
    invoice.setdefault('events', []).append(dict(actor=actor, note=note, created_at=stamp(now)))


def start_invoice(invoice, now):
    if invoice['status'] != 'draft':
        raise ValueError('Only a draft can be started.')
    due = parse_date(invoice['due_date'])
    steps = sorted((s for s in invoice['followups'] if s['state'] == 'pending'), key=lambda s: s['offset_days'])
    if not steps:
        raise ValueError('Add at least one pending reminder before starting.')
    for step in steps:
        scheduled = datetime.combine(due + timedelta(days=step['offset_days']), datetime.min.time(), IST).replace(hour=10)
        step['scheduled_at'] = stamp(scheduled)
    due_steps = [s for s in steps if s['scheduled_at'] <= stamp(now)]
    for step in due_steps[:-1]:
        step['state'] = 'skipped'
    if due_steps:
        due_steps[-1]['scheduled_at'] = stamp(now)
    invoice.update(status='active', paused=False)
    record(invoice, 'owner', 'Started reminders', now)


def next_reminder(invoice, now, immediate=False):
    if invoice['status'] != 'active' or invoice.get('paused'):
        return None
    steps = [s for s in invoice['followups'] if s['state'] == 'pending' and s.get('scheduled_at')]
    if not steps:
        return None
    step = min(steps, key=lambda s: s['scheduled_at'])
    last = max((s['sent_at'] for s in invoice['followups'] if s['state'] == 'sent' and s.get('sent_at')), default=None)
    if not immediate and (step['scheduled_at'] > stamp(now) or (last and datetime.fromisoformat(last.replace('Z', '+00:00')) > now - timedelta(days=3))):
        return None
    return step


def client_reply(invoice, kind, note, now):
    if invoice['status'] in ('draft', 'paid', 'cancelled'):
        raise ValueError('This invoice is not accepting replies.')
    if kind == 'promise':
        promised = parse_date(note)
        if not ist_date(now) <= promised <= ist_date(now) + timedelta(days=60):
            raise ValueError('Choose a date from today to 60 days ahead.')
        invoice.update(status='promised', promised_date=note)
        message = 'Promised payment on ' + note
    elif kind == 'dispute':
        if not note.strip():
            raise ValueError('Describe the problem briefly.')
        invoice.update(status='disputed', promised_date=None)
        message = 'Problem: ' + note
    elif kind == 'paid':
        invoice.update(status='payment_claimed', promised_date=None)
        message = 'Payment claimed' + (': ' + note if note else '')
    else:
        raise ValueError('Choose a promise, problem or payment claim.')
    record(invoice, 'client', message, now)


def owner_action(invoice, action, now):
    if invoice['status'] in ('paid', 'cancelled'):
        raise ValueError('This invoice is closed.')
    if action == 'paid':
        invoice['status'] = 'paid'
    elif action == 'cancel':
        invoice['status'] = 'cancelled'
    elif action == 'pause':
        invoice['paused'] = True
    elif action == 'resume':
        invoice['paused'] = False
        if invoice['status'] in ('promised', 'disputed', 'payment_claimed'):
            invoice.update(status='active', promised_date=None)
    else:
        raise ValueError('Unknown owner action.')
    if action in ('paid', 'cancel'):
        for step in invoice['followups']:
            if step['state'] == 'pending':
                step['state'] = 'skipped'
    record(invoice, 'owner', 'Owner: ' + action, now)


def resume_expired_promise(invoice, now):
    if invoice['status'] == 'promised' and invoice.get('promised_date') and parse_date(invoice['promised_date']) < ist_date(now):
        invoice.update(status='active', promised_date=None)
        record(invoice, 'system', 'Promise date passed; reminders resumed', now)
        return True
    return False

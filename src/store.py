"""Business persistence. The database adapter supplies all, run and batch."""
from uuid import uuid4
from domain import (utc_now, stamp, ist_date, parse_date, parse_rupees, default_followups,
                    start_invoice, owner_action, client_reply, days_late)


def new_id():
    return str(uuid4())


class DuplicateInvoice(ValueError):
    def __init__(self, existing_id):
        super().__init__('An invoice with this client and number already exists. Open the existing draft or use a different number.')
        self.existing_id = existing_id


class D1Database:
    """Cloudflare D1 adapter. Imports the runtime bridge only for batch calls."""
    def __init__(self, binding):
        self.binding = binding

    def statement(self, sql, args):
        return self.binding.prepare(sql).bind(*args)

    @staticmethod
    def convert(result):
        return result.to_py() if hasattr(result, 'to_py') else result

    async def all(self, sql, args=()):
        result = await self.statement(sql, args).all()
        return self.convert(result)['results']

    async def run(self, sql, args=()):
        return self.convert(await self.statement(sql, args).run())

    async def batch(self, statements):
        from pyodide.ffi import to_js
        prepared = [self.statement(sql, args) for sql, args in statements]
        return self.convert(await self.binding.batch(to_js(prepared)))


class InvoiceStore:
    def __init__(self, db):
        self.db = db

    def event(self, invoice_id, actor, note, now):
        return ('INSERT INTO events (id,invoice_id,actor,note,created_at) VALUES (?,?,?,?,?)',
                (new_id(), invoice_id, actor, note, stamp(now)))

    async def get(self, invoice_id):
        rows = await self.db.all('SELECT * FROM invoices WHERE id = ?', (invoice_id,))
        if not rows:
            raise ValueError('Invoice not found. Check the invoice ID.')
        invoice = dict(rows[0])
        invoice['paused'] = bool(invoice['paused'])
        invoice['followups'] = await self.db.all('SELECT * FROM followups WHERE invoice_id = ? ORDER BY offset_days,id', (invoice_id,))
        invoice['events'] = await self.db.all('SELECT actor,note,created_at FROM events WHERE invoice_id = ? ORDER BY created_at,id', (invoice_id,))
        return invoice

    async def list(self, now=None):
        now = now or utc_now()
        rows = await self.db.all('SELECT id FROM invoices ORDER BY created_at DESC')
        result = []
        for row in rows:
            invoice = await self.get(row['id'])
            invoice['days_late'] = days_late(invoice, now)
            result.append(invoice)
        return result

    @staticmethod
    def validate_steps(steps):
        if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
            raise ValueError('Add between 1 and 20 reminders.')
        for step in steps:
            offset = step.get('offset_days')
            if type(offset) is not int or abs(offset) > 365 or not str(step.get('subject', '')).strip() or not str(step.get('body', '')).strip():
                raise ValueError('Each reminder needs a day offset, subject and body.')

    @staticmethod
    def step_insert(invoice_id, step):
        return ('INSERT INTO followups (id,invoice_id,offset_days,subject,body,state) VALUES (?,?,?,?,?,?)',
                (new_id(), invoice_id, step['offset_days'], step['subject'], step['body'], 'pending'))

    async def create(self, data, now=None):
        now = now or utc_now()
        name = str(data.get('client_name', '')).strip()
        if not name:
            raise ValueError('Provide the client name.')
        due = parse_date(data.get('due_date'))
        issue = parse_date(data.get('issue_date') or ist_date(now).isoformat())
        if issue > due:
            raise ValueError('Use an issue date on or before the due date.')
        amount = parse_rupees(data.get('amount'))
        invoice_id = new_id()
        number = str(data.get('number') or f'PP-{invoice_id[:8].upper()}').strip()
        existing = await self.db.all('SELECT id FROM invoices WHERE client_name = ? COLLATE NOCASE AND number = ? COLLATE NOCASE', (name, number))
        if existing:
            raise DuplicateInvoice(existing[0]['id'])
        steps = data.get('followups') or default_followups()
        self.validate_steps(steps)
        statements = [('INSERT INTO invoices (id,number,client_name,client_email,client_phone,amount_paise,description,issue_date,due_date,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       (invoice_id, number, name, data.get('client_email', ''), data.get('client_phone', ''), amount,
                        data.get('description', ''), issue.isoformat(), due.isoformat(), 'draft', stamp(now))),
                      *(self.step_insert(invoice_id, step) for step in steps), self.event(invoice_id, 'system', 'Draft created', now)]
        await self.db.batch(statements)
        return await self.get(invoice_id)

    async def replace_followups(self, invoice_id, steps, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        self.validate_steps(steps)
        if invoice['status'] in ('paid', 'cancelled') or any(s['state'] == 'sending' for s in invoice['followups']):
            raise ValueError('Closed invoices or reminders being sent cannot be edited.')
        await self.db.batch([
            ("DELETE FROM followups WHERE invoice_id = ? AND state IN ('pending','skipped','failed')", (invoice_id,)),
            *(self.step_insert(invoice_id, step) for step in steps),
            ("UPDATE invoices SET status = 'draft', paused = 0, promised_date = NULL WHERE id = ?", (invoice_id,)),
            self.event(invoice_id, 'system', 'Follow-ups replaced for review', now)])

    async def save_details(self, invoice_id, data, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        if invoice['status'] in ('paid', 'cancelled'):
            raise ValueError('Closed invoices cannot be edited.')
        issue, due = parse_date(data.get('issue_date')), parse_date(data.get('due_date'))
        if not data.get('number', '').strip() or not data.get('client_name', '').strip() or issue > due:
            raise ValueError('Enter an invoice number, client name and valid dates.')
        amount = parse_rupees(data.get('amount'))
        await self.db.batch([("UPDATE invoices SET number = ?, client_name = ?, client_email = ?, client_phone = ?, amount_paise = ?, description = ?, issue_date = ?, due_date = ?, status = 'draft', paused = 0, promised_date = NULL WHERE id = ?",
                             (data['number'], data['client_name'], data.get('client_email', ''), data.get('client_phone', ''), amount,
                              data.get('description', ''), issue.isoformat(), due.isoformat(), invoice_id)),
                             self.event(invoice_id, 'owner', 'Invoice edited for review', now)])

    async def start(self, invoice_id, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        start_invoice(invoice, now)
        await self.db.batch([
            ("UPDATE invoices SET status = 'active', paused = 0 WHERE id = ? AND status = 'draft'", (invoice_id,)),
            *(("UPDATE followups SET state = ?, scheduled_at = ? WHERE id = ? AND state = 'pending'", (s['state'], s.get('scheduled_at'), s['id']))
              for s in invoice['followups'] if s['state'] in ('pending', 'skipped')),
            self.event(invoice_id, 'owner', 'Started reminders', now)])

    async def action(self, invoice_id, action, now=None, note=''):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        owner_action(invoice, action, now)
        statements = [('UPDATE invoices SET status = ?, paused = ?, promised_date = ? WHERE id = ?',
                       (invoice['status'], int(invoice['paused']), invoice.get('promised_date'), invoice_id))]
        if action in ('paid', 'cancel'):
            statements.append(("UPDATE followups SET state = 'skipped' WHERE invoice_id = ? AND state = 'pending'", (invoice_id,)))
        statements.append(self.event(invoice_id, 'owner', note or 'Owner: ' + action, now))
        await self.db.batch(statements)

    async def reply(self, invoice_id, kind, note, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        client_reply(invoice, kind, note, now)
        await self.db.batch([('UPDATE invoices SET status = ?, promised_date = ? WHERE id = ?',
                              (invoice['status'], invoice.get('promised_date'), invoice_id)),
                             self.event(invoice_id, 'client', invoice['events'][-1]['note'], now)])

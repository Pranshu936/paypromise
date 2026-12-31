"""Business persistence. The database adapter supplies all, run and batch."""
from uuid import uuid4
from domain import (utc_now, stamp, ist_date, parse_date, parse_rupees, default_followups,
                    start_invoice, owner_action, client_reply, days_late)


MAX_TEXT_LENGTHS = {
    'client_name': 200,
    'client_email': 320,
    'client_phone': 40,
    'number': 100,
    'description': 5000,
}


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
        # The Workers RPC bridge unwraps its D1PreparedStatement wrappers when
        # converting a Python list. Keep the wrappers alive until batch() has
        # received them; converting the list through pyodide.to_js or a manual
        # JS Array destroys the borrowed statement proxies too early.
        prepared = [self.statement(sql, args) for sql, args in statements]
        return self.convert(await self.binding.batch(prepared))


class InvoiceStore:
    def __init__(self, db, account_id=None):
        self.db = db
        self.account_id = account_id

    def _scope(self, alias=''):
        if self.account_id is None:
            return '', ()
        prefix = (alias + '.') if alias else ''
        return f' AND {prefix}account_id = ?', (self.account_id,)

    def _owned(self, table, columns, values):
        if self.account_id is None:
            return f'INSERT INTO {table} ({columns}) VALUES ({",".join("?" for _ in values)})', tuple(values)
        return f'INSERT INTO {table} ({columns},account_id) VALUES ({",".join("?" for _ in values)},?)', tuple(values) + (self.account_id,)

    def event(self, invoice_id, actor, note, now):
        return self._owned('events', 'id,invoice_id,actor,note,created_at',
                           (new_id(), invoice_id, actor, note, stamp(now)))

    async def get(self, invoice_id):
        scope, scope_args = self._scope('i')
        rows = await self.db.all('SELECT i.* FROM invoices i WHERE i.id = ?' + scope, (invoice_id,) + scope_args)
        if not rows:
            raise ValueError('Invoice not found. Check the invoice ID.')
        invoice = dict(rows[0])
        invoice['paused'] = bool(invoice['paused'])
        fscope, fargs = self._scope('f')
        escope, eargs = self._scope('e')
        invoice['followups'] = await self.db.all('SELECT f.* FROM followups f WHERE f.invoice_id = ?' + fscope + ' ORDER BY offset_days,id', (invoice_id,) + fargs)
        invoice['events'] = await self.db.all('SELECT e.actor,e.note,e.created_at FROM events e WHERE e.invoice_id = ?' + escope + ' ORDER BY created_at,id', (invoice_id,) + eargs)
        return invoice

    async def get_public(self, invoice_id):
        """Read only fields needed by the public page, without timeline queries."""
        scope, scope_args = self._scope('i')
        rows = await self.db.all('SELECT i.* FROM invoices i WHERE i.id = ?' + scope, (invoice_id,) + scope_args)
        if not rows:
            raise ValueError('Invoice not found. Check the invoice ID.')
        invoice = dict(rows[0])
        invoice['paused'] = bool(invoice['paused'])
        return invoice

    async def list(self, now=None):
        now = now or utc_now()
        scope, scope_args = self._scope('i')
        rows = await self.db.all('SELECT i.* FROM invoices i WHERE 1=1' + scope + ' ORDER BY created_at DESC', scope_args)
        if not rows:
            return []
        ids = [row['id'] for row in rows]
        placeholders = ','.join('?' for _ in ids)
        fscope, fargs = self._scope('f')
        escope, eargs = self._scope('e')
        followups = await self.db.all('SELECT f.* FROM followups f WHERE f.invoice_id IN (' + placeholders + ')' + fscope + ' ORDER BY offset_days,id', tuple(ids) + fargs)
        events = await self.db.all('SELECT e.invoice_id,e.actor,e.note,e.created_at FROM events e WHERE e.invoice_id IN (' + placeholders + ')' + escope + ' ORDER BY created_at,id', tuple(ids) + eargs)
        followups_by_invoice = {invoice_id: [] for invoice_id in ids}
        events_by_invoice = {invoice_id: [] for invoice_id in ids}
        for followup in followups:
            followups_by_invoice[followup['invoice_id']].append(followup)
        for event in events:
            invoice_id = event.pop('invoice_id')
            events_by_invoice[invoice_id].append(event)
        result = []
        for row in rows:
            invoice = dict(row)
            invoice['paused'] = bool(invoice['paused'])
            invoice['followups'] = followups_by_invoice[invoice['id']]
            invoice['events'] = events_by_invoice[invoice['id']]
            invoice['days_late'] = days_late(invoice, now)
            result.append(invoice)
        return result

    @staticmethod
    def validate_steps(steps):
        if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
            raise ValueError('Add between 1 and 20 reminders.')
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError('Each reminder must be an object.')
            offset = step.get('offset_days')
            subject = str(step.get('subject', '')).strip()
            body = str(step.get('body', '')).strip()
            if type(offset) is not int or abs(offset) > 365 or not subject or not body or len(subject) > 200 or len(body) > 10000:
                raise ValueError('Each reminder needs a day offset, subject and body.')

    @staticmethod
    def _validate_text_fields(data):
        for field, limit in MAX_TEXT_LENGTHS.items():
            value = data.get(field, '') or ''
            if len(str(value)) > limit:
                raise ValueError(f'{field.replace("_", " ").capitalize()} is too long.')

    def step_insert(self, invoice_id, step):
        return self._owned('followups', 'id,invoice_id,offset_days,subject,body,state',
                           (new_id(), invoice_id, step['offset_days'], step['subject'], step['body'], 'pending'))

    async def create(self, data, now=None):
        now = now or utc_now()
        name = str(data.get('client_name', '')).strip()
        if not name:
            raise ValueError('Provide the client name.')
        self._validate_text_fields(data)
        due = parse_date(data.get('due_date'))
        issue = parse_date(data.get('issue_date') or ist_date(now).isoformat())
        if issue > due:
            raise ValueError('Use an issue date on or before the due date.')
        amount = parse_rupees(data.get('amount'))
        invoice_id = new_id()
        number = str(data.get('number') or f'PP-{invoice_id[:8].upper()}').strip()
        scope, scope_args = self._scope('i')
        existing = await self.db.all('SELECT i.id FROM invoices i WHERE i.client_name = ? COLLATE NOCASE AND i.number = ? COLLATE NOCASE' + scope, (name, number) + scope_args)
        if existing:
            raise DuplicateInvoice(existing[0]['id'])
        steps = data.get('followups') or default_followups()
        self.validate_steps(steps)
        statements = [self._owned('invoices', 'id,number,client_name,client_email,client_phone,amount_paise,description,issue_date,due_date,status,created_at',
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
            ("DELETE FROM followups WHERE invoice_id = ? AND state IN ('pending','skipped','failed')" + (' AND account_id = ?' if self.account_id else ''), (invoice_id,) + ((self.account_id,) if self.account_id else ())),
            *(self.step_insert(invoice_id, step) for step in steps),
            ("UPDATE invoices SET status = 'draft', paused = 0, promised_date = NULL WHERE id = ?" + (' AND account_id = ?' if self.account_id else ''), (invoice_id,) + ((self.account_id,) if self.account_id else ())),
            self.event(invoice_id, 'system', 'Follow-ups replaced for review', now)])

    async def save_details(self, invoice_id, data, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        if invoice['status'] in ('paid', 'cancelled'):
            raise ValueError('Closed invoices cannot be edited.')
        self._validate_text_fields(data)
        issue, due = parse_date(data.get('issue_date')), parse_date(data.get('due_date'))
        if not data.get('number', '').strip() or not data.get('client_name', '').strip() or issue > due:
            raise ValueError('Enter an invoice number, client name and valid dates.')
        amount = parse_rupees(data.get('amount'))
        await self.db.batch([("UPDATE invoices SET number = ?, client_name = ?, client_email = ?, client_phone = ?, amount_paise = ?, description = ?, issue_date = ?, due_date = ?, status = 'draft', paused = 0, promised_date = NULL WHERE id = ?" + (' AND account_id = ?' if self.account_id else ''),
                             (data['number'], data['client_name'], data.get('client_email', ''), data.get('client_phone', ''), amount,
                              data.get('description', ''), issue.isoformat(), due.isoformat(), invoice_id) + ((self.account_id,) if self.account_id else ())),
                             self.event(invoice_id, 'owner', 'Invoice edited for review', now)])

    async def start(self, invoice_id, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        start_invoice(invoice, now)
        await self.db.batch([
            ("UPDATE invoices SET status = 'active', paused = 0 WHERE id = ? AND status = 'draft'" + (' AND account_id = ?' if self.account_id else ''), (invoice_id,) + ((self.account_id,) if self.account_id else ())),
            *(("UPDATE followups SET state = ?, scheduled_at = ? WHERE id = ? AND state = 'pending'" + (' AND account_id = ?' if self.account_id else ''), (s['state'], s.get('scheduled_at'), s['id']) + ((self.account_id,) if self.account_id else ()))
              for s in invoice['followups'] if s['state'] in ('pending', 'skipped')),
            self.event(invoice_id, 'owner', 'Started reminders', now)])

    async def action(self, invoice_id, action, now=None, note=''):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        owner_action(invoice, action, now)
        statements = [('UPDATE invoices SET status = ?, paused = ?, promised_date = ? WHERE id = ?' + (' AND account_id = ?' if self.account_id else ''),
                       (invoice['status'], int(invoice['paused']), invoice.get('promised_date'), invoice_id))]
        if self.account_id:
            statements[0] = (statements[0][0], statements[0][1] + (self.account_id,))
        if action in ('paid', 'cancel'):
            statements.append(("UPDATE followups SET state = 'skipped' WHERE invoice_id = ? AND state = 'pending'" + (' AND account_id = ?' if self.account_id else ''), (invoice_id,) + ((self.account_id,) if self.account_id else ())))
        statements.append(self.event(invoice_id, 'owner', note or 'Owner: ' + action, now))
        await self.db.batch(statements)

    async def reply(self, invoice_id, kind, note, now=None):
        now = now or utc_now()
        invoice = await self.get(invoice_id)
        client_reply(invoice, kind, note, now)
        owner = self if self.account_id else InvoiceStore(self.db, invoice.get('account_id'))
        args = (invoice['status'], invoice.get('promised_date'), invoice_id) + ((owner.account_id,) if owner.account_id else ())
        await self.db.batch([('UPDATE invoices SET status = ?, promised_date = ? WHERE id = ?' + (' AND account_id = ?' if owner.account_id else ''), args),
                             owner.event(invoice_id, 'client', invoice['events'][-1]['note'], now)])

    async def stop_reminders(self, invoice_id, now=None):
        """Stop future reminders from a public client link."""
        now = now or utc_now()
        invoice = await self.get_public(invoice_id)
        if invoice['status'] in ('draft', 'paid', 'cancelled'):
            raise ValueError('This invoice is not accepting reminder changes.')
        owner = self if self.account_id else InvoiceStore(self.db, invoice.get('account_id'))
        args = (invoice_id,) + ((owner.account_id,) if owner.account_id else ())
        await self.db.batch([
            ('UPDATE invoices SET paused = 1 WHERE id = ?' + (' AND account_id = ?' if owner.account_id else ''), args),
            owner.event(invoice_id, 'client', 'Client stopped reminders', now),
        ])

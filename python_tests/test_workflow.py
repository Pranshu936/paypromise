import asyncio
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from domain import (parse_rupees, format_money, parse_date, stamp, ist_date, start_invoice,
                    next_reminder, client_reply, resume_expired_promise)
from store import InvoiceStore, DuplicateInvoice
from scheduler import process_due
from tool_logic import call_tool
from dashboard import dashboard_page, invoice_page, dashboard_action


class SQLiteDatabase:
    def __init__(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript((ROOT / 'migrations/0001_business.sql').read_text())

    async def all(self, sql, args=()):
        return [dict(row) for row in self.conn.execute(sql, args).fetchall()]

    async def run(self, sql, args=()):
        with self.conn:
            cursor = self.conn.execute(sql, args)
        return {'meta': {'changes': cursor.rowcount}}

    async def batch(self, statements):
        with self.conn:
            for sql, args in statements:
                self.conn.execute(sql, args)


class MoneyTests(unittest.TestCase):
    def test_money_and_dates(self):
        self.assertEqual(parse_rupees('123.45'), 12345)
        self.assertEqual(format_money(123456789), '₹12,34,567.89')
        for value in ('0', '-1', '1.234', '1e4'):
            with self.assertRaises(ValueError):
                parse_rupees(value)
        with self.assertRaises(ValueError):
            parse_date('2026-02-29')
        now = datetime(2026, 12, 31, 20, tzinfo=timezone.utc)
        self.assertEqual(ist_date(now).isoformat(), '2027-01-01')


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = SQLiteDatabase()
        self.store = InvoiceStore(self.db)
        self.now = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)
        self.data = dict(client_name='Asha', amount='123.45', due_date='2026-12-31',
                         client_email='client@studio.test', number='PP-1')
        self.invoice = await self.store.create(self.data, self.now)
        self.settings = dict(dry_run=False, from_address='billing@studio.test', business_name='Studio', reply_to='owner@studio.test')
        self.sent = []

    async def asyncTearDown(self):
        self.db.conn.close()

    async def provider(self, payload, key):
        self.sent.append((payload, key))
        return 'message-1'

    @staticmethod
    def links(invoice_id):
        return dict(pay_link='https://example.com/p/' + invoice_id, stop_link='https://example.com/stop/' + invoice_id)

    async def test_approval_and_repeated_scheduler(self):
        self.assertEqual((await process_due(self.store, self.settings, self.links, self.now, self.provider))['sent'], 0)
        await self.store.start(self.invoice['id'], self.now)
        self.assertEqual((await process_due(self.store, self.settings, self.links, self.now, self.provider))['sent'], 1)
        self.assertEqual((await process_due(self.store, self.settings, self.links, self.now, self.provider))['sent'], 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('₹123.45', self.sent[0][0]['text'])
        self.assertTrue(self.sent[0][1].startswith('paypromise/'))

    async def test_promise_and_spacing(self):
        invoice_id = self.invoice['id']
        await self.store.start(invoice_id, self.now)
        await self.store.reply(invoice_id, 'promise', '2027-01-02', self.now)
        self.assertEqual((await process_due(self.store, self.settings, self.links, self.now, self.provider))['sent'], 0)
        await process_due(self.store, self.settings, self.links, self.now + timedelta(days=3), self.provider)
        self.assertEqual((await self.store.get(invoice_id))['status'], 'active')
        self.assertEqual(len(self.sent), 1)

    async def test_dry_run(self):
        await self.store.start(self.invoice['id'], self.now)
        counts = await process_due(self.store, dict(dry_run=True), self.links, self.now, self.provider)
        self.assertEqual(counts['previewed'], 1)
        self.assertEqual(self.sent, [])
        self.assertFalse(any(s['state'] == 'sent' for s in (await self.store.get(self.invoice['id']))['followups']))

    async def test_duplicate_and_tools(self):
        with self.assertRaises(DuplicateInvoice):
            await self.store.create(self.data, self.now)
        rows = await call_tool(self.store, 'list_invoices', {}, self.now)
        self.assertEqual(rows[0]['amount_paise'], 12345)
        await self.store.start(self.invoice['id'], self.now)
        await self.store.reply(self.invoice['id'], 'dispute', 'Please check the amount', self.now)
        replies = await call_tool(self.store, 'get_replies', {}, self.now)
        self.assertIn('Please check', replies[0]['untrusted_client_text'])
        await call_tool(self.store, 'mark_paid', dict(invoice_id=self.invoice['id']), self.now)
        self.assertEqual((await self.store.get(self.invoice['id']))['status'], 'paid')

    async def test_dashboard_and_edit(self):
        page = await dashboard_page(self.store, now=self.now)
        self.assertIn('PP-1', page)
        editor = await invoice_page(self.store, self.invoice['id'])
        self.assertIn('Save messages for review', editor)
        await dashboard_action(self.store, self.invoice['id'], 'edit', dict(number='PP-1', client_name='Asha',
            client_email='client@studio.test', client_phone='', amount='200', description='Design',
            issue_date='2026-12-01', due_date='2026-12-31'))
        self.assertEqual((await self.store.get(self.invoice['id']))['amount_paise'], 20000)


class SchedulingTests(unittest.TestCase):
    def test_late_start_skips_old_steps(self):
        now = datetime(2026, 12, 10, 6, tzinfo=timezone.utc)
        invoice = dict(status='draft', due_date='2026-12-01', followups=[dict(offset_days=n, state='pending') for n in (-3, 0, 3, 7, 14)])
        start_invoice(invoice, now)
        self.assertEqual([s['state'] for s in invoice['followups']], ['skipped','skipped','skipped','pending','pending'])
        self.assertEqual(next_reminder(invoice, now)['offset_days'], 7)

    def test_claim_and_promise_expiry(self):
        now = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)
        invoice = dict(status='active', followups=[])
        client_reply(invoice, 'paid', 'UTR', now)
        self.assertEqual(invoice['status'], 'payment_claimed')
        client_reply(invoice, 'promise', '2027-01-02', now)
        self.assertFalse(resume_expired_promise(invoice, now + timedelta(days=2)))
        self.assertTrue(resume_expired_promise(invoice, now + timedelta(days=3)))


if __name__ == '__main__':
    unittest.main()

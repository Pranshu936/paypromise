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
from security import BootstrapAlreadyComplete, create_account, login, rotate_mcp_secret, verify_secret
from bootstrap import bootstrap_owner
from mcp import handle_rpc
from public import invoice_page as public_invoice_page, upi_uri


class SQLiteDatabase:
    def __init__(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript((ROOT / 'migrations/0001_business.sql').read_text())
        self.conn.executescript('ALTER TABLE followups ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0; ALTER TABLE followups ADD COLUMN next_attempt_at TEXT;')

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

    async def test_delivery_failure_is_scheduled_for_retry(self):
        await self.store.start(self.invoice['id'], self.now)

        async def failing_provider(payload, key):
            raise RuntimeError('temporary provider outage')

        counts = await process_due(self.store, self.settings, self.links, self.now, failing_provider)
        self.assertEqual(counts['failed'], 1)
        followup = next(step for step in (await self.store.get(self.invoice['id']))['followups'] if step['attempts'] == 1)
        self.assertEqual(followup['state'], 'pending')
        self.assertEqual(followup['attempts'], 1)
        self.assertIn('temporary provider outage', followup['error'])
        self.assertGreater(followup['next_attempt_at'], stamp(self.now))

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
        owner_page = await invoice_page(self.store, self.invoice['id'])
        self.assertIn('Client updates', owner_page)
        self.assertIn('Please check the amount', owner_page)
        await call_tool(self.store, 'mark_paid', dict(invoice_id=self.invoice['id']), self.now)
        self.assertEqual((await self.store.get(self.invoice['id']))['status'], 'paid')

    async def test_malformed_followup_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.store.create({**self.data, 'followups': ['not-an-object']}, self.now)

    async def test_dashboard_and_edit(self):
        page = await dashboard_page(self.store, now=self.now)
        self.assertIn('PP-1', page)
        self.assertIn('metric-grid', page)
        self.assertIn('status-draft', page)
        editor = await invoice_page(self.store, self.invoice['id'])
        self.assertIn('Save messages for review', editor)
        self.assertIn('Invoice information', editor)
        self.assertIn('Owner actions', editor)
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


class PublicPaymentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = SQLiteDatabase()
        self.store = InvoiceStore(self.db)
        now = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)
        self.invoice = await self.store.create(dict(client_name='Asha', amount='123.45',
            due_date='2026-12-31', number='PP-PUBLIC'), now)
        await self.store.start(self.invoice['id'], now)
        self.invoice = await self.store.get(self.invoice['id'])
        self.settings = dict(business_name='Studio & Co', upi_id='studio@upi')

    async def asyncTearDown(self):
        self.db.conn.close()

    async def test_public_page_has_payment_qr_and_reply_forms(self):
        uri = upi_uri(self.invoice, self.settings)
        self.assertIn('upi://pay?', uri)
        self.assertIn('pa=studio%40upi', uri)
        page = public_invoice_page(self.invoice, self.settings)
        self.assertIn('quickchart.io/qr', page)
        self.assertIn('payment-layout', page)
        self.assertIn('Payment request', page)
        self.assertIn('/reply', page)
        self.assertIn('Stop future reminders', page)

    async def test_client_reply_and_stop_are_recorded(self):
        await self.store.reply(self.invoice['id'], 'dispute', 'The amount needs checking')
        updated = await self.store.get(self.invoice['id'])
        self.assertEqual(updated['status'], 'disputed')
        self.assertTrue(any(event['actor'] == 'client' for event in updated['events']))
        await self.store.stop_reminders(self.invoice['id'])
        self.assertTrue((await self.store.get(self.invoice['id']))['paused'])


class SecurityIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'migrations/0001_business.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0002_security.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0003_backfill_scoped_rows.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0004_delivery_and_token_indexes.sql').read_text())
        self.a_id, self.a_mcp = await create_account(self.db_adapter, 'a@example.test', 'a-very-long-password')
        self.b_id, self.b_mcp = await create_account(self.db_adapter, 'b@example.test', 'b-very-long-password')
        self.a = InvoiceStore(self.db_adapter, self.a_id)
        self.b = InvoiceStore(self.db_adapter, self.b_id)
        now = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)
        self.invoice = await self.a.create(dict(client_name='Asha', amount='10', due_date='2026-12-31', number='A-1'), now)

    @property
    def db_adapter(self):
        parent = self

        class Adapter:
            async def all(_, sql, args=()):
                return [dict(row) for row in parent.db.execute(sql, args).fetchall()]

            async def run(_, sql, args=()):
                with parent.db:
                    cursor = parent.db.execute(sql, args)
                return {'meta': {'changes': cursor.rowcount}}

            async def batch(_, statements):
                with parent.db:
                    for sql, args in statements:
                        parent.db.execute(sql, args)

        return Adapter()

    async def asyncTearDown(self):
        self.db.close()

    async def test_each_account_only_sees_its_own_rows_and_token_is_hashed(self):
        self.assertEqual(await self.b.list(), [])
        with self.assertRaises(ValueError):
            await self.b.get(self.invoice['id'])
        stored_hashes = [row['mcp_token_hash'] for row in self.db.execute('SELECT mcp_token_hash FROM accounts')]
        self.assertNotIn(self.a_mcp, stored_hashes)
        session, csrf, account_id = await login(self.db_adapter, 'a@example.test', 'a-very-long-password')
        self.assertEqual(account_id, self.a_id)
        self.assertTrue(session and csrf)
        self.assertTrue(verify_secret(self.a_mcp, (await self.db_adapter.all('SELECT mcp_token_hash FROM accounts WHERE id = ?', (self.a_id,)))[0]['mcp_token_hash']))

    async def test_other_account_cannot_change_invoice(self):
        with self.assertRaises(ValueError):
            await self.b.action(self.invoice['id'], 'paid')
        self.assertEqual((await self.a.get(self.invoice['id']))['status'], 'draft')

    async def test_public_reply_is_visible_to_the_owning_account(self):
        public_store = InvoiceStore(self.db_adapter)
        await self.a.start(self.invoice['id'])
        await public_store.reply(self.invoice['id'], 'dispute', 'Public client update')
        owner_invoice = await self.a.get(self.invoice['id'])
        self.assertTrue(any('Public client update' in event['note'] for event in owner_invoice['events']))


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = SQLiteDatabase()
        self.store = InvoiceStore(self.db)

    async def asyncTearDown(self):
        self.db.conn.close()

    async def test_initialize_and_tools_list(self):
        initialized = await handle_rpc(self.store, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})
        self.assertEqual(initialized['result']['protocolVersion'], '2025-03-26')
        listed = await handle_rpc(self.store, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        self.assertEqual({tool['name'] for tool in listed['result']['tools']},
                         {'create_invoice', 'list_invoices', 'get_replies', 'update_followups', 'mark_paid'})

    async def test_tools_call_returns_mcp_content(self):
        response = await handle_rpc(self.store, {
            'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
            'params': {'name': 'list_invoices', 'arguments': {}},
        })
        self.assertEqual(response['result']['content'][0]['type'], 'text')
        self.assertEqual(response['result']['isError'], False)

    async def test_notifications_have_no_response(self):
        response = await handle_rpc(self.store, {'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self.assertIsNone(response)


class BootstrapTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'migrations/0001_business.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0002_security.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0003_backfill_scoped_rows.sql').read_text())
        self.db.executescript((ROOT / 'migrations/0004_delivery_and_token_indexes.sql').read_text())

    async def asyncTearDown(self):
        self.db.close()

    class Adapter:
        def __init__(self, parent):
            self.parent = parent

        async def all(self, sql, args=()):
            return [dict(row) for row in self.parent.db.execute(sql, args).fetchall()]

        async def run(self, sql, args=()):
            with self.parent.db:
                cursor = self.parent.db.execute(sql, args)
            return {'meta': {'changes': cursor.rowcount}}

    async def test_bootstrap_creates_once_and_only_stores_hash(self):
        db = self.Adapter(self)
        secret = (await bootstrap_owner(db, 'owner@example.test', 'a-very-long-password'))[1]
        row = self.db.execute('SELECT password_hash, mcp_token_hash FROM accounts').fetchone()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM accounts').fetchone()[0], 1)
        self.assertNotIn(secret, tuple(row))
        self.assertTrue(verify_secret(secret, row['mcp_token_hash']))

        with self.assertRaises(BootstrapAlreadyComplete):
            await bootstrap_owner(db, 'second@example.test', 'another-long-password')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM accounts').fetchone()[0], 1)

    async def test_concurrent_bootstrap_has_one_winner(self):
        db = self.Adapter(self)
        results = await asyncio.gather(
            bootstrap_owner(db, 'first@example.test', 'first-long-password'),
            bootstrap_owner(db, 'second@example.test', 'second-long-password'),
            return_exceptions=True,
        )
        self.assertEqual(sum(isinstance(result, tuple) for result in results), 1)
        self.assertEqual(sum(isinstance(result, BootstrapAlreadyComplete) for result in results), 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM accounts').fetchone()[0], 1)

    async def test_secret_rotation_requires_password_and_invalidates_old_secret(self):
        db = self.Adapter(self)
        old_secret = (await bootstrap_owner(db, 'owner@example.test', 'a-very-long-password'))[1]
        new_secret = await rotate_mcp_secret(db, 'owner@example.test', 'a-very-long-password')
        row = self.db.execute('SELECT mcp_token_hash FROM accounts').fetchone()
        self.assertNotEqual(old_secret, new_secret)
        self.assertFalse(verify_secret(old_secret, row['mcp_token_hash']))
        self.assertTrue(verify_secret(new_secret, row['mcp_token_hash']))
        with self.assertRaises(PermissionError):
            await rotate_mcp_secret(db, 'owner@example.test', 'wrong-password')


if __name__ == '__main__':
    unittest.main()

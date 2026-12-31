"""Business operations called by the MCP adapter."""
from domain import STATUSES, parse_date, utc_now
from store import DuplicateInvoice


async def call_tool(store, name, args, now=None):
    now = now or utc_now()
    try:
        if name == 'create_invoice':
            invoice = await store.create(args, now)
            return dict(id=invoice['id'], status=invoice['status'])
        if name == 'list_invoices':
            status = args.get('status')
            if status and status not in STATUSES:
                raise ValueError('Choose a valid invoice status.')
            rows = await store.list(now)
            return [dict(id=i['id'], number=i['number'], client_name=i['client_name'], amount_paise=i['amount_paise'],
                         currency='INR', status=i['status'], days_late=i['days_late'], promised_date=i.get('promised_date'))
                    for i in rows if (not status or i['status'] == status) and
                    (not args.get('overdue_only') or (i['days_late'] > 0 and i['status'] not in ('draft', 'paid', 'cancelled')))]
        if name == 'get_replies':
            since = args.get('since')
            if since:
                from datetime import datetime
                try:
                    since = datetime.fromisoformat(since.replace('Z', '+00:00'))
                    if since.tzinfo is None:
                        raise ValueError()
            
                except ValueError as exc:
                    raise ValueError('Use an ISO timestamp with a timezone for since.') from exc
            rows = [await store.get(args['invoice_id'])] if args.get('invoice_id') else await store.list(now)
            return [dict(invoice_id=i['id'], at=e['created_at'], untrusted_client_text=e['note'])
                    for i in rows for e in i['events'] if e['actor'] == 'client' and
                    (not since or datetime.fromisoformat(e['created_at'].replace('Z', '+00:00')) >= since)]
        if name == 'update_followups':
            await store.replace_followups(args['invoice_id'], args['followups'], now)
            return dict(id=args['invoice_id'], status='draft')
        if name == 'mark_paid':
            await store.action(args['invoice_id'], 'paid', now, args.get('note') or 'Marked paid')
            return dict(id=args['invoice_id'], status='paid')
        raise ValueError('Unknown tool name.')
    except DuplicateInvoice as exc:
        return dict(error=str(exc), existing_id=exc.existing_id)
    except (ValueError, KeyError, TypeError) as exc:
        return dict(error=str(exc))

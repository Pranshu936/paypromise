"""Server-rendered owner views and form actions. The Worker does not mount them yet."""
from xml.etree import ElementTree as ET
from domain import format_money, render_message, STATUSES, utc_now


def node(parent, tag, text=None, **attrs):
    item = ET.SubElement(parent, tag, {k.rstrip('_').replace('_', '-'): str(v) for k, v in attrs.items()})
    if text is not None:
        item.text = str(text)
    return item


def layout(title):
    root = ET.Element('html', lang='en')
    head = node(root, 'head')
    node(head, 'meta', charset='utf-8')
    node(head, 'meta', name='viewport', content='width=device-width,initial-scale=1')
    node(head, 'title', title + ' · PayPromise')
    node(head, 'style', 'body{font:16px/1.5 system-ui;background:#f5f7f4;color:#20332e;margin:auto;max-width:960px;padding:18px}section{background:white;border:1px solid #dce5df;border-radius:12px;padding:18px;margin:14px 0}label,input,textarea{display:block}input,textarea{box-sizing:border-box;width:100%;padding:8px;margin:5px 0 12px}button,a{color:#11634c}button{padding:8px 14px}pre{white-space:pre-wrap}td,th{text-align:left;padding:8px}')
    body = node(root, 'body')
    node(body, 'header', 'PayPromise')
    return root, node(body, 'main')


def field(form, label, name, value, multiline=False, kind='text'):
    item = node(form, 'label', label)
    if multiline:
        node(item, 'textarea', value, name=name)
    else:
        node(item, 'input', name=name, value=value, type=kind)


def render(root):
    return '<!doctype html>' + ET.tostring(root, encoding='unicode', method='html')


def csrf_field(parent, token):
    node(parent, 'input', name='csrf', value=token, type='hidden')


async def dashboard_page(store, status=None, now=None, csrf_token=''):
    invoices = await store.list(now or utc_now())
    root, main = layout('Dashboard')
    node(main, 'h1', 'Invoice dashboard')
    open_invoices = [i for i in invoices if i['status'] not in ('draft', 'paid', 'cancelled')]
    totals = node(main, 'section')
    for label, rows in [('Outstanding', open_invoices), ('Overdue', [i for i in open_invoices if i['days_late'] > 0]),
                        ('Promised', [i for i in open_invoices if i['status'] == 'promised'])]:
        node(totals, 'p', label + ' ' + format_money(sum(i['amount_paise'] for i in rows)))
    section = node(main, 'section')
    node(section, 'h2', 'Invoices')
    form = node(section, 'form', method='get')
    select = node(form, 'select', name='status')
    for value in ('', *STATUSES):
        attrs = {'selected': 'selected'} if value == (status or '') else {}
        node(select, 'option', value or 'All', value=value, **attrs)
    node(form, 'button', 'Filter')
    table = node(section, 'table')
    header = node(table, 'tr')
    for title in ('Invoice', 'Client', 'Amount', 'Status'):
        node(header, 'th', title)
    visible = [i for i in invoices if not status or i['status'] == status]
    for invoice in visible:
        row = node(table, 'tr')
        node(node(row, 'td'), 'a', invoice['number'], href='/dashboard/' + invoice['id'])
        for value in (invoice['client_name'], format_money(invoice['amount_paise']), invoice['status']):
            node(row, 'td', value)
    if not visible:
        node(section, 'p', 'No invoices match this view.')
    return render(root)


async def invoice_page(store, invoice_id, csrf_token=''):
    invoice = await store.get(invoice_id)
    root, main = layout(invoice['number'])
    node(main, 'a', '← Dashboard', href='/dashboard')
    node(main, 'h1', invoice['number'])
    node(main, 'p', invoice['status'])
    section = node(main, 'section')
    node(section, 'h2', 'Edit invoice')
    form = node(section, 'form', method='post', action=f'/dashboard/{invoice_id}/edit')
    csrf_field(form, csrf_token)
    for title, name, value, kind in [('Number','number',invoice['number'],'text'), ('Client','client_name',invoice['client_name'],'text'),
            ('Email','client_email',invoice['client_email'],'email'), ('Phone','client_phone',invoice['client_phone'],'tel'),
            ('Amount in rupees','amount',f"{invoice['amount_paise'] / 100:.2f}",'text'), ('Issue date','issue_date',invoice['issue_date'],'date'),
            ('Due date','due_date',invoice['due_date'],'date')]:
        field(form, title, name, value, kind=kind)
    field(form, 'Description', 'description', invoice['description'], multiline=True)
    node(form, 'button', 'Save for review')
    section = node(main, 'section')
    node(section, 'h2', 'Follow-ups')
    form = node(section, 'form', method='post', action=f'/dashboard/{invoice_id}/followups')
    csrf_field(form, csrf_token)
    for step in invoice['followups']:
        if step['state'] == 'pending':
            field(form, 'Days from due date', 'offset', step['offset_days'], kind='number')
            field(form, 'Subject', 'subject', step['subject'])
            field(form, 'Body', 'body', step['body'], multiline=True)
        else:
            node(section, 'p', step['subject'] + ' · ' + step['state'])
    node(form, 'button', 'Save messages for review')
    pending = next((s for s in invoice['followups'] if s['state'] == 'pending'), None)
    if pending:
        node(section, 'h3', 'Preview')
        node(section, 'pre', render_message(pending['body'], invoice, '[invoice link]'))
    actions = node(main, 'section')
    options = ('start', 'cancel') if invoice['status'] == 'draft' else ('pause', 'resume', 'paid', 'cancel') if invoice['status'] not in ('paid', 'cancelled') else ()
    for action in options:
        form = node(actions, 'form', method='post', action=f'/dashboard/{invoice_id}/{action}')
        csrf_field(form, csrf_token)
        node(form, 'button', action.capitalize())
    timeline = node(main, 'section')
    node(timeline, 'h2', 'Timeline')
    for event in reversed(invoice['events']):
        node(timeline, 'p', f"{event['actor']} · {event['note']} · {event['created_at']}")
    return render(root)


async def dashboard_action(store, invoice_id, action, form, csrf_expected=None):
    if csrf_expected is not None:
        from security import verify_secret
        if not verify_secret(form.get('csrf', ''), csrf_expected):
            raise PermissionError('Invalid CSRF token.')
    if action == 'edit':
        await store.save_details(invoice_id, form)
    elif action == 'followups':
        def values(key):
            value = form.get(key, [])
            return value if isinstance(value, list) else [value]
        offsets, subjects, bodies = values('offset'), values('subject'), values('body')
        if not len(offsets) == len(subjects) == len(bodies):
            raise ValueError('Check the reminder fields.')
        await store.replace_followups(invoice_id, [dict(offset_days=int(o), subject=s, body=b) for o, s, b in zip(offsets, subjects, bodies)])
    elif action == 'start':
        await store.start(invoice_id)
    elif action in ('pause', 'resume', 'paid', 'cancel'):
        await store.action(invoice_id, action)
    else:
        raise ValueError('Unknown action.')
    return '/dashboard/' + invoice_id

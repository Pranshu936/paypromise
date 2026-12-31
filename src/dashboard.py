"""Server-rendered owner views and form actions."""
from xml.etree import ElementTree as ET

from domain import format_money, render_message, STATUSES, utc_now


STYLE = '''
:root{color-scheme:light;--ink:#172a35;--muted:#61727d;--line:#dce5e9;--surface:#fff;--canvas:#f4f7f8;--brand:#0f766e;--brand-dark:#0b5c57;--brand-soft:#e7f5f2;--amber:#9a6700;--amber-soft:#fff6d8;--red:#b42318;--red-soft:#fff0ee;--blue:#2257a7;--blue-soft:#edf3ff;--shadow:0 12px 30px rgba(21,47,57,.07)}
*{box-sizing:border-box}html{background:var(--canvas)}body{margin:0;font:15px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:var(--ink);background:var(--canvas);min-height:100vh}body,button,input,select,textarea{font-family:inherit}a{color:var(--brand-dark);text-underline-offset:3px}a:hover{color:var(--brand)}button,.button{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:1px solid transparent;border-radius:9px;padding:10px 15px;font-size:14px;font-weight:700;line-height:1.2;text-decoration:none;cursor:pointer;transition:background .16s ease,border-color .16s ease,box-shadow .16s ease,transform .16s ease}button:hover,.button:hover{transform:translateY(-1px)}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid rgba(15,118,110,.25);outline-offset:2px}.button-primary,button:not(.button-secondary):not(.button-quiet):not(.button-danger){background:var(--brand);color:#fff}.button-primary:hover,button:not(.button-secondary):not(.button-quiet):not(.button-danger):hover{background:var(--brand-dark);box-shadow:0 6px 14px rgba(15,118,110,.2)}.button-secondary{background:#fff;border-color:var(--line);color:var(--ink)}.button-secondary:hover{background:#f7fafb;border-color:#bfd0d5}.button-quiet{background:transparent;color:var(--brand-dark);padding-left:8px;padding-right:8px}.button-danger{background:#fff;color:var(--red);border-color:#f1c9c5}.button-danger:hover{background:var(--red-soft)}
.site-header{height:72px;background:#fff;border-bottom:1px solid var(--line);display:flex;align-items:center}.site-header-inner{width:min(1120px,calc(100% - 40px));margin:auto;display:flex;align-items:center;justify-content:space-between;gap:20px}.brand{display:inline-flex;align-items:center;gap:11px;color:var(--ink);font-weight:800;letter-spacing:-.02em;text-decoration:none}.brand-mark{display:grid;place-items:center;width:32px;height:32px;border-radius:10px;background:var(--brand);color:#fff;font-size:12px;letter-spacing:.02em;box-shadow:0 5px 12px rgba(15,118,110,.22)}.header-context{color:var(--muted);font-size:13px}.page{width:min(1120px,calc(100% - 40px));margin:0 auto;padding:42px 0 64px}.page-header{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin-bottom:28px}.eyebrow{margin:0 0 7px;color:var(--brand-dark);font-size:11px;font-weight:800;letter-spacing:.13em;text-transform:uppercase}.page-title{margin:0;font-size:clamp(28px,4vw,38px);line-height:1.12;letter-spacing:-.045em}.page-subtitle{margin:9px 0 0;color:var(--muted);max-width:650px}.card{background:var(--surface);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);padding:24px}.card + .card{margin-top:18px}.card-title{margin:0;font-size:18px;letter-spacing:-.025em}.card-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:20px}.card-description{margin:5px 0 0;color:var(--muted);font-size:13px}.metric-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-bottom:24px}.metric-card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:20px 22px;box-shadow:var(--shadow)}.metric-label{margin:0;color:var(--muted);font-size:13px;font-weight:700}.metric-value{margin:8px 0 0;font-size:25px;font-weight:800;letter-spacing:-.04em}.metric-meta{margin:5px 0 0;color:var(--muted);font-size:12px}.toolbar{display:flex;align-items:flex-end;justify-content:space-between;gap:18px;margin-bottom:20px}.toolbar-form{display:flex;align-items:flex-end;gap:10px}.field{display:block;min-width:0}.field-label{display:block;margin-bottom:7px;color:#40535e;font-size:12px;font-weight:800;letter-spacing:.01em}.input,.select,.textarea{width:100%;border:1px solid #cfdae0;border-radius:9px;background:#fff;color:var(--ink);padding:10px 12px;font-size:14px;box-shadow:inset 0 1px 2px rgba(15,35,45,.03);transition:border-color .16s ease,box-shadow .16s ease}.input:hover,.select:hover,.textarea:hover{border-color:#a9bec5}.input:focus,.select:focus,.textarea:focus{border-color:var(--brand);box-shadow:0 0 0 3px rgba(15,118,110,.12);outline:0}.textarea{min-height:104px;resize:vertical}.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:11px}.data-table{width:100%;border-collapse:collapse;min-width:620px}.data-table th{padding:12px 15px;background:#f7fafb;color:var(--muted);font-size:11px;letter-spacing:.08em;text-align:left;text-transform:uppercase}.data-table td{padding:15px;border-top:1px solid #edf1f2;vertical-align:middle}.data-table tbody tr:hover{background:#fbfdfd}.invoice-link{font-weight:800}.client-cell{display:flex;flex-direction:column;gap:2px}.client-name{font-weight:700}.client-email{color:var(--muted);font-size:12px}.amount-cell{font-weight:750;white-space:nowrap}.empty-state{padding:44px 20px;text-align:center}.empty-icon{display:grid;place-items:center;width:46px;height:46px;margin:0 auto 14px;border-radius:14px;background:var(--brand-soft);color:var(--brand-dark);font-weight:900}.empty-state h3{margin:0;font-size:17px}.empty-state p{margin:7px auto 0;color:var(--muted);max-width:420px}.status{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:5px 10px;font-size:11px;font-weight:800;letter-spacing:.02em;text-transform:capitalize;white-space:nowrap}.status:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}.status-draft{background:#f0f3f4;color:#60717a}.status-active{background:var(--brand-soft);color:var(--brand-dark)}.status-promised{background:var(--blue-soft);color:var(--blue)}.status-disputed,.status-payment_claimed{background:var(--amber-soft);color:var(--amber)}.status-paid{background:#eaf7ed;color:#28733b}.status-cancelled{background:var(--red-soft);color:var(--red)}.back-link{display:inline-flex;align-items:center;gap:7px;margin-bottom:20px;font-size:13px;font-weight:750;text-decoration:none}.invoice-header{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin-bottom:24px}.invoice-title{margin:0;font-size:36px;letter-spacing:-.05em}.invoice-summary{display:flex;align-items:center;gap:10px;margin-top:10px;color:var(--muted);font-size:13px}.invoice-summary strong{color:var(--ink);font-size:15px}.action-row{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:9px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px 16px}.form-grid .field-wide{grid-column:1/-1}.step-list{display:grid;gap:12px}.step-editor{padding:16px;border:1px solid var(--line);border-radius:12px;background:#fbfcfc}.step-editor-grid{display:grid;grid-template-columns:150px minmax(0,1fr);gap:14px}.step-state{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;margin-bottom:13px}.step-number{font-size:12px;color:var(--muted);font-weight:800}.step-copy{color:var(--muted);font-size:12px}.preview{margin-top:18px;padding:16px;background:#f7fafb;border:1px dashed #c7d6da;border-radius:11px}.preview-label{margin:0 0 8px;color:var(--muted);font-size:11px;font-weight:800;letter-spacing:.1em;text-transform:uppercase}.preview-body{margin:0;white-space:pre-wrap;color:#40535e;font-size:13px}.timeline{display:grid;gap:0}.timeline-item{display:grid;grid-template-columns:12px 1fr;gap:12px;position:relative;padding-bottom:18px}.timeline-item:last-child{padding-bottom:0}.timeline-dot{position:relative;z-index:1;width:10px;height:10px;margin-top:5px;border:2px solid var(--brand);border-radius:50%;background:#fff}.timeline-item:not(:last-child) .timeline-dot:after{content:"";position:absolute;top:8px;left:2px;width:2px;height:calc(100% + 18px);background:#d6ebe8}.timeline-note{margin:0;font-weight:700}.timeline-time{margin:3px 0 0;color:var(--muted);font-size:12px}.auth-shell{min-height:calc(100vh - 72px);display:grid;place-items:center;padding:40px 0}.auth-card{width:min(440px,100%);padding:32px}.auth-logo{display:grid;place-items:center;width:42px;height:42px;margin-bottom:22px;border-radius:13px;background:var(--brand);color:#fff;font-weight:900}.auth-card h1{margin:0;font-size:28px;letter-spacing:-.045em}.auth-card p{color:var(--muted)}.auth-form{display:grid;gap:17px;margin-top:26px}.auth-form .button{width:100%;margin-top:5px}.alert{padding:11px 13px;border:1px solid #f1c9c5;border-radius:9px;background:var(--red-soft);color:var(--red);font-size:13px}
@media (max-width:760px){.site-header-inner,.page{width:min(100% - 28px,1120px)}.page{padding-top:30px}.page-header,.invoice-header,.toolbar{display:block}.page-header .action-row,.invoice-header .action-row{justify-content:flex-start;margin-top:18px}.metric-grid{grid-template-columns:1fr;gap:10px}.card{padding:18px}.form-grid{grid-template-columns:1fr}.form-grid .field-wide{grid-column:auto}.step-editor-grid{grid-template-columns:1fr;gap:12px}.toolbar-form{margin-top:16px}.invoice-title{font-size:29px}}
'''


def node(parent, tag, text=None, **attrs):
    item = ET.SubElement(parent, tag, {k.rstrip('_').replace('_', '-'): str(v) for k, v in attrs.items()})
    if text is not None:
        item.text = str(text)
    return item


def layout(title, context='Owner workspace'):
    root = ET.Element('html', lang='en')
    head = node(root, 'head')
    node(head, 'meta', charset='utf-8')
    node(head, 'meta', name='viewport', content='width=device-width,initial-scale=1')
    node(head, 'title', title + ' · PayPromise')
    node(head, 'style', STYLE)
    body = node(root, 'body')
    header = node(body, 'header', class_='site-header')
    inner = node(header, 'div', class_='site-header-inner')
    brand = node(inner, 'a', href='/', class_='brand', aria_label='PayPromise home')
    node(brand, 'span', 'PP', class_='brand-mark')
    node(brand, 'span', 'PayPromise')
    node(inner, 'span', context, class_='header-context')
    return root, node(body, 'main', class_='page')


def field(form, label, name, value, multiline=False, kind='text', wide=False):
    item = node(form, 'label', class_='field' + (' field-wide' if wide else ''))
    node(item, 'span', label, class_='field-label')
    if multiline:
        node(item, 'textarea', value, name=name, class_='textarea')
    else:
        node(item, 'input', name=name, value=value, type=kind, class_='input')


def render(root):
    return '<!doctype html>' + ET.tostring(root, encoding='unicode', method='html')


def csrf_field(parent, token):
    node(parent, 'input', name='csrf', value=token, type='hidden')


def status_badge(status):
    return status.replace('_', ' ')


async def dashboard_page(store, status=None, now=None, csrf_token=''):
    invoices = await store.list(now or utc_now())
    root, main = layout('Dashboard')
    header = node(main, 'div', class_='page-header')
    intro = node(header, 'div')
    node(intro, 'p', 'Receivables overview', class_='eyebrow')
    node(intro, 'h1', 'Invoice dashboard', class_='page-title')
    node(intro, 'p', 'Track outstanding payments, review client updates, and keep every reminder on schedule.', class_='page-subtitle')
    open_invoices = [i for i in invoices if i['status'] not in ('draft', 'paid', 'cancelled')]
    overdue = [i for i in open_invoices if i['days_late'] > 0]
    promised = [i for i in open_invoices if i['status'] == 'promised']
    metrics = node(main, 'div', class_='metric-grid')
    for label, rows, meta in [('Outstanding', open_invoices, 'Active invoices'), ('Overdue', overdue, 'Needs attention'), ('Promised', promised, 'Awaiting client payment')]:
        card = node(metrics, 'section', class_='metric-card')
        node(card, 'p', label, class_='metric-label')
        node(card, 'p', format_money(sum(i['amount_paise'] for i in rows)), class_='metric-value')
        node(card, 'p', meta, class_='metric-meta')
    section = node(main, 'section', class_='card')
    toolbar = node(section, 'div', class_='toolbar')
    heading = node(toolbar, 'div')
    node(heading, 'h2', 'Invoices', class_='card-title')
    node(heading, 'p', f'{len(invoices)} total invoice' + ('' if len(invoices) == 1 else 's'), class_='card-description')
    form = node(toolbar, 'form', method='get', class_='toolbar-form')
    select_field = node(form, 'label', class_='field')
    node(select_field, 'span', 'Filter by status', class_='field-label')
    select = node(select_field, 'select', name='status', class_='select')
    for value in ('', *STATUSES):
        attrs = {'selected': 'selected'} if value == (status or '') else {}
        node(select, 'option', value.replace('_', ' ').title() if value else 'All statuses', value=value, **attrs)
    node(form, 'button', 'Apply filter', class_='button-secondary')
    table_wrap = node(section, 'div', class_='table-wrap')
    table = node(table_wrap, 'table', class_='data-table')
    head_row = node(node(table, 'thead'), 'tr')
    for title in ('Invoice', 'Client', 'Amount', 'Status'):
        node(head_row, 'th', title)
    visible = [i for i in invoices if not status or i['status'] == status]
    body = node(table, 'tbody')
    for invoice in visible:
        row = node(body, 'tr')
        cell = node(row, 'td')
        node(cell, 'a', invoice['number'], href='/dashboard/' + invoice['id'], class_='invoice-link')
        client = node(row, 'td', class_='client-cell')
        node(client, 'span', invoice['client_name'], class_='client-name')
        if invoice.get('client_email'):
            node(client, 'span', invoice['client_email'], class_='client-email')
        node(row, 'td', format_money(invoice['amount_paise']), class_='amount-cell')
        node(node(row, 'td'), 'span', status_badge(invoice['status']), class_='status status-' + invoice['status'])
    if not visible:
        empty = node(section, 'div', class_='empty-state')
        node(empty, 'div', '—', class_='empty-icon')
        node(empty, 'h3', 'No invoices here yet')
        node(empty, 'p', 'Create an invoice through Claude MCP, then return here to review and start its reminders.')
    return render(root)


async def invoice_page(store, invoice_id, csrf_token=''):
    invoice = await store.get(invoice_id)
    root, main = layout(invoice['number'])
    node(main, 'a', '← Back to dashboard', href='/dashboard', class_='back-link')
    header = node(main, 'div', class_='invoice-header')
    intro = node(header, 'div')
    node(intro, 'p', 'Invoice details', class_='eyebrow')
    node(intro, 'h1', invoice['number'], class_='invoice-title')
    summary = node(intro, 'div', class_='invoice-summary')
    node(summary, 'span', 'Client', class_='client-email')
    node(summary, 'strong', invoice['client_name'])
    node(summary, 'span', 'Amount', class_='client-email')
    node(summary, 'strong', format_money(invoice['amount_paise']))
    node(header, 'span', status_badge(invoice['status']), class_='status status-' + invoice['status'])
    section = node(main, 'section', class_='card')
    heading = node(section, 'div', class_='card-heading')
    heading_copy = node(heading, 'div')
    node(heading_copy, 'h2', 'Invoice information', class_='card-title')
    node(heading_copy, 'p', 'Update details before sending reminders.', class_='card-description')
    form = node(section, 'form', method='post', action=f'/dashboard/{invoice_id}/edit')
    csrf_field(form, csrf_token)
    grid = node(form, 'div', class_='form-grid')
    for title, name, value, kind in [('Invoice number','number',invoice['number'],'text'), ('Client name','client_name',invoice['client_name'],'text'),
            ('Client email','client_email',invoice['client_email'],'email'), ('Phone','client_phone',invoice['client_phone'],'tel'),
            ('Amount in rupees','amount',f"{invoice['amount_paise'] / 100:.2f}",'text'), ('Issue date','issue_date',invoice['issue_date'],'date'),
            ('Due date','due_date',invoice['due_date'],'date')]:
        field(grid, title, name, value, kind=kind)
    field(grid, 'Description', 'description', invoice['description'], multiline=True, wide=True)
    node(form, 'button', 'Save for review', class_='button-primary')
    section = node(main, 'section', class_='card')
    heading = node(section, 'div', class_='card-heading')
    heading_copy = node(heading, 'div')
    node(heading_copy, 'h2', 'Follow-ups', class_='card-title')
    node(heading_copy, 'p', 'Tune the reminder sequence before approval.', class_='card-description')
    form = node(section, 'form', method='post', action=f'/dashboard/{invoice_id}/followups')
    csrf_field(form, csrf_token)
    steps = node(form, 'div', class_='step-list')
    pending_index = 0
    for step in invoice['followups']:
        if step['state'] == 'pending':
            pending_index += 1
            editor = node(steps, 'div', class_='step-editor')
            state = node(editor, 'div', class_='step-state')
            node(state, 'span', f'Reminder {pending_index}', class_='step-number')
            node(state, 'span', 'Ready to edit', class_='step-copy')
            editor_grid = node(editor, 'div', class_='step-editor-grid')
            field(editor_grid, 'Days from due date', 'offset', step['offset_days'], kind='number')
            field(editor_grid, 'Subject', 'subject', step['subject'])
            field(editor_grid, 'Message', 'body', step['body'], multiline=True, wide=True)
        else:
            compact = node(steps, 'div', class_='step-editor')
            state = node(compact, 'div', class_='step-state')
            node(state, 'span', step['subject'].replace('{{invoice_number}}', invoice['number']), class_='step-number')
            node(state, 'span', step['state'].title(), class_='status status-' + ('active' if step['state'] == 'sent' else 'draft'))
    node(form, 'button', 'Save messages for review', class_='button-secondary')
    pending = next((s for s in invoice['followups'] if s['state'] == 'pending'), None)
    if pending:
        preview = node(section, 'div', class_='preview')
        node(preview, 'p', 'Message preview', class_='preview-label')
        node(preview, 'pre', render_message(pending['body'], invoice, '[invoice link]'), class_='preview-body')
    actions = node(main, 'section', class_='card')
    heading = node(actions, 'div', class_='card-heading')
    heading_copy = node(heading, 'div')
    node(heading_copy, 'h2', 'Owner actions', class_='card-title')
    node(heading_copy, 'p', 'Control the invoice lifecycle and reminder status.', class_='card-description')
    action_row = node(actions, 'div', class_='action-row')
    options = ('start', 'cancel') if invoice['status'] == 'draft' else ('pause', 'resume', 'paid', 'cancel') if invoice['status'] not in ('paid', 'cancelled') else ()
    for action in options:
        form = node(action_row, 'form', method='post', action=f'/dashboard/{invoice_id}/{action}')
        csrf_field(form, csrf_token)
        class_name = 'button-primary' if action == 'start' else 'button-danger' if action in ('cancel', 'paid') else 'button-secondary'
        node(form, 'button', action.replace('_', ' ').title(), class_=class_name)
    client_updates = [event for event in invoice['events'] if event['actor'] == 'client']
    updates = node(main, 'section', class_='card')
    heading = node(updates, 'div', class_='card-heading')
    heading_copy = node(heading, 'div')
    node(heading_copy, 'h2', 'Client updates', class_='card-title')
    node(heading_copy, 'p', 'Replies submitted from the public invoice page.', class_='card-description')
    if client_updates:
        update_list = node(updates, 'div', class_='timeline')
        for event in reversed(client_updates):
            item = node(update_list, 'div', class_='timeline-item')
            node(item, 'span', class_='timeline-dot')
            content = node(item, 'div')
            node(content, 'p', event['note'], class_='timeline-note')
            node(content, 'p', event['created_at'], class_='timeline-time')
    else:
        node(updates, 'p', 'No client updates yet. The client must choose Promise payment, Send problem, or I paid.', class_='card-description')
    timeline = node(main, 'section', class_='card')
    heading = node(timeline, 'div', class_='card-heading')
    heading_copy = node(heading, 'div')
    node(heading_copy, 'h2', 'Activity', class_='card-title')
    node(heading_copy, 'p', 'A clear record of changes and client events.', class_='card-description')
    timeline_list = node(timeline, 'div', class_='timeline')
    for event in reversed(invoice['events']):
        item = node(timeline_list, 'div', class_='timeline-item')
        node(item, 'span', class_='timeline-dot')
        content = node(item, 'div')
        node(content, 'p', f"{event['actor'].title()} · {event['note']}", class_='timeline-note')
        node(content, 'p', event['created_at'], class_='timeline-time')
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

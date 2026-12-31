"""Low-CPU public invoice and client-response pages."""
from html import escape
from urllib.parse import quote

from domain import format_money


def upi_uri(invoice, settings):
    upi_id = str(settings.get('upi_id', '')).strip()
    if not upi_id:
        return ''
    params = [('pa', upi_id), ('pn', settings.get('business_name') or 'PayPromise'),
              ('am', f"{invoice['amount_paise'] / 100:.2f}"),
              ('cu', invoice.get('currency') or 'INR'), ('tn', invoice['number'])]
    return 'upi://pay?' + '&'.join(f'{key}={quote(str(value), safe="")}' for key, value in params)


def _text(value):
    return escape(str(value), quote=False)


def _attr(value):
    return escape(str(value), quote=True)


def _qr_url(uri):
    return 'https://quickchart.io/qr?size=240&text=' + quote(uri, safe='')


def invoice_page(invoice, settings, message=''):
    number = _text(invoice['number'])
    invoice_id = _attr(invoice['id'])
    body = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<title>{number} · PayPromise</title>',
        '<style>body{font:16px/1.5 system-ui;background:#f5f7f4;color:#20332e;margin:auto;max-width:960px;padding:18px}'
        'section{background:white;border:1px solid #dce5df;border-radius:12px;padding:18px;margin:14px 0}'
        'label,input,textarea{display:block}input,textarea{box-sizing:border-box;width:100%;padding:8px;margin:5px 0 12px}'
        'button,a{color:#11634c}button{padding:8px 14px}</style></head><body>',
        '<header>PayPromise</header><main>',
        f'<h1>{number}</h1>',
        f'<p>{_text(invoice["client_name"])} · {_text(format_money(invoice["amount_paise"]))} · due {_text(invoice["due_date"])}</p>',
    ]
    if invoice.get('description'):
        body.append(f'<p>{_text(invoice["description"])}</p>')
    if message:
        body.append(f'<p>{_text(message)}</p>')
    body.append('<section><h2>Payment</h2>')
    uri = upi_uri(invoice, settings)
    if uri:
        body.extend([
            f'<p>Pay {_text(format_money(invoice["amount_paise"]))} by UPI to {_text(settings["upi_id"])}.</p>',
            f'<img alt="UPI payment QR code" src="{_attr(_qr_url(uri))}" width="240" height="240">',
            f'<p>{_text(uri)}</p>',
        ])
    else:
        body.append('<p>Payment instructions are not configured yet. Reply below with an update.</p>')
    body.append('</section>')
    if invoice['status'] not in ('draft', 'paid', 'cancelled'):
        body.extend([
            '<section><h2>Send an update</h2>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="promise" type="hidden">',
            '<label>I will pay on (YYYY-MM-DD)</label><input name="note" type="date" required><button>Promise payment</button></form>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="dispute" type="hidden">',
            '<label>Problem or question</label><textarea name="note" required></textarea><button>Send problem</button></form>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="paid" type="hidden">',
            '<label>Payment reference (optional)</label><input name="note"><button>I paid</button></form>',
            '</section>',
            f'<form method="post" action="/stop/{invoice_id}"><button>Stop future reminders</button></form>',
        ])
    body.append('</main></body></html>')
    return ''.join(body)

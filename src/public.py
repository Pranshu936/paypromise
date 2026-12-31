"""Low-CPU public invoice and client-response pages."""
from html import escape
from urllib.parse import quote

from dashboard import STYLE
from domain import format_money


PUBLIC_STYLE = '''.public-shell{width:min(920px,calc(100% - 32px));margin:0 auto;padding:38px 0 60px}.public-brand{margin-bottom:40px}.public-brand .brand-mark{display:inline-grid;margin-right:10px;vertical-align:middle}.public-brand strong{vertical-align:middle;font-size:16px}.public-invoice-card{padding:32px}.public-invoice-title{display:flex;align-items:flex-start;justify-content:space-between;gap:20px}.public-invoice-title h1{margin:0;font-size:34px;letter-spacing:-.05em}.public-invoice-meta{display:flex;flex-wrap:wrap;gap:18px;margin-top:12px;color:var(--muted);font-size:13px}.public-invoice-meta strong{display:block;color:var(--ink);font-size:15px}.payment-layout{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(250px,.9fr);gap:20px;margin-top:24px}.payment-box,.reply-box{border:1px solid var(--line);border-radius:14px;padding:22px;background:#fff}.payment-box{background:linear-gradient(145deg,#f1fbf9,#fff)}.payment-box h2,.reply-box h2{margin:0;font-size:27px;letter-spacing:-.04em}.payment-box p{color:var(--muted)}.qr-frame{display:flex;align-items:center;justify-content:center;width:240px;height:240px;margin:18px auto 14px;border:10px solid #fff;border-radius:15px;background:#fff;box-shadow:0 8px 24px rgba(15,60,65,.12)}.qr-frame img{display:block;width:100%;height:100%;border-radius:7px}.upi-code{overflow-wrap:anywhere;margin:0;color:var(--muted);font-size:11px}.reply-box form{padding:18px 0;border-top:1px solid #edf1f2}.reply-box form:first-of-type{border-top:0;padding-top:8px}.stop-form{margin-top:16px}.success-message{margin:18px 0 0;padding:11px 13px;border:1px solid #bde3d8;border-radius:9px;background:var(--brand-soft);color:var(--brand-dark);font-size:13px}@media (max-width:760px){.public-shell{width:min(100% - 22px,920px);padding-top:24px}.public-invoice-card{padding:20px}.public-invoice-title{display:block}.public-invoice-title h1{font-size:29px}.public-invoice-title .status{margin-top:13px}.payment-layout{grid-template-columns:1fr}.reply-box{margin-top:0}}'''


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


def _qr_url(uri, provider='https://quickchart.io/qr'):
    return provider.rstrip('/') + '?size=240&text=' + quote(uri, safe='')


def invoice_page(invoice, settings, message=''):
    number = _text(invoice['number'])
    invoice_id = _attr(invoice['id'])
    body = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<title>{number} · PayPromise</title><style>{STYLE}{PUBLIC_STYLE}</style></head><body>',
        '<main class="public-shell">',
        '<div class="public-brand"><span class="brand-mark">PP</span><strong>PayPromise</strong></div>',
        '<section class="card public-invoice-card">',
        '<div class="public-invoice-title">',
        f'<div><p class="eyebrow">Payment request</p><h1>{number}</h1>',
        f'<div class="public-invoice-meta"><span>From <strong>{_text(settings.get("business_name") or "PayPromise")}</strong></span>',
        f'<span>Due <strong>{_text(invoice["due_date"])}</strong></span>',
        f'<span>Client <strong>{_text(invoice["client_name"])}</strong></span></div></div>',
        f'<span class="status status-{invoice["status"]}">{_text(invoice["status"].replace("_", " "))}</span>',
        '</div>',
    ]
    if invoice.get('description'):
        body.append(f'<p class="page-subtitle">{_text(invoice["description"])}</p>')
    if message:
        body.append(f'<div class="success-message" role="status">{_text(message)}</div>')
    body.extend(['<div class="payment-layout"><section class="payment-box">', '<p class="eyebrow">Amount due</p>',
                 f'<h2>{_text(format_money(invoice["amount_paise"]))}</h2>'])
    uri = upi_uri(invoice, settings)
    if uri:
        body.extend([
            f'<p>Scan the QR code with your UPI app to pay { _text(settings["upi_id"]) }.</p>',
            f'<div class="qr-frame"><img alt="UPI payment QR code" src="{_attr(_qr_url(uri, settings.get("qr_provider_url") or "https://quickchart.io/qr"))}" width="220" height="220"></div>',
            f'<p class="upi-code">{_text(uri)}</p>',
        ])
    else:
        body.append('<p>Payment instructions are not configured yet. Reply below with an update.</p>')
    body.append('</section>')
    if invoice['status'] not in ('draft', 'paid', 'cancelled'):
        body.extend([
            '<section class="reply-box"><p class="eyebrow">Need to update the owner?</p><h2>Send an update</h2>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="promise" type="hidden">',
            '<label class="field"><span class="field-label">I will pay on</span><input class="input" name="note" type="date" required></label><button class="button-primary">Promise payment</button></form>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="dispute" type="hidden">',
            '<label class="field"><span class="field-label">Problem or question</span><textarea class="textarea" name="note" required></textarea></label><button class="button-secondary">Send problem</button></form>',
            f'<form method="post" action="/p/{invoice_id}/reply"><input name="kind" value="paid" type="hidden">',
            '<label class="field"><span class="field-label">Payment reference (optional)</span><input class="input" name="note"></label><button class="button-secondary">I paid</button></form>',
            '</section></div>',
            f'<form class="stop-form" method="post" action="/stop/{invoice_id}"><button class="button-quiet">Stop future reminders</button></form>',
        ])
    else:
        body.append('</div>')
    body.extend(['</section></main></body></html>'])
    return ''.join(body)

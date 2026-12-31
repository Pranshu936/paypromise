"""Reminder composition and Resend delivery."""
import json
import re
from domain import render_message


def compose_reminder(invoice, step, pay_link, stop_link):
    if invoice['status'] != 'active' or invoice.get('paused') or step['state'] != 'sending':
        raise ValueError('Only a claimed reminder on an active invoice can be delivered.')
    if not pay_link or not stop_link:
        raise ValueError('Provide the invoice and stop reminder links.')
    subject = render_message(step['subject'], invoice, pay_link)
    text = render_message(step['body'], invoice, pay_link)
    if pay_link not in text:
        text += '\n\nView invoice: ' + pay_link
    if stop_link not in text:
        text += '\nStop reminders: ' + stop_link
    return dict(subject=subject, text=text)


async def resend_send(payload, key, api_key):
    """Send through the Workers fetch runtime. Called only for real delivery."""
    from js import fetch, Object
    from pyodide.ffi import to_js
    options = {'method': 'POST', 'headers': {'Authorization': 'Bearer ' + api_key,
               'Content-Type': 'application/json', 'Idempotency-Key': key}, 'body': json.dumps(payload)}
    response = await fetch('https://api.resend.com/emails', to_js(options, dict_converter=Object.fromEntries))
    result = (await response.json()).to_py()
    if not response.ok or not result.get('id'):
        raise ValueError(result.get('message', 'The email provider did not return a message ID.'))
    return result['id']


async def deliver_reminder(invoice, step, links, settings, provider=None):
    message = compose_reminder(invoice, step, links['pay_link'], links['stop_link'])
    if settings.get('dry_run', True):
        return dict(mode='dry_run', **message)
    recipient = invoice.get('client_email', '')
    if not recipient or re.search(r'@(?:[^@]+\.)?example\.com$', recipient, re.I):
        raise ValueError('Provide a real client email address before sending.')
    if not all(settings.get(k) for k in ('from_address', 'business_name', 'reply_to')):
        raise ValueError('Complete the sender settings before sending.')
    payload = dict(**{'from': f"{settings['business_name']} <{settings['from_address']}>"},
                   to=recipient, reply_to=settings['reply_to'], **message)
    key = 'paypromise/' + step['id']
    if provider is None:
        if not settings.get('api_key'):
            raise ValueError('Resend is not configured.')
        message_id = await resend_send(payload, key, settings['api_key'])
    else:
        message_id = await provider(payload, key)
    return dict(mode='sent', message_id=message_id)

"""Cloudflare Python Worker entry point."""
import json
from workers import WorkerEntrypoint, Response
from store import D1Database, InvoiceStore
from tool_logic import call_tool
from mcp import handle_rpc
from dashboard import layout, node, render, dashboard_page, invoice_page, dashboard_action
from security import login, session_account, check_csrf, account_from_mcp, enforce_rate_limit
from scheduler import process_due
from public import invoice_page as public_invoice_page


def _cookie(request, name):
    header = request.headers.get('Cookie') or ''
    for item in header.split(';'):
        key, _, value = item.strip().partition('=')
        if key == name:
            return value
    return ''


def _form_values(form):
    value = form.to_py() if hasattr(form, 'to_py') else form
    if isinstance(value, dict):
        return {str(k): (v.to_py() if hasattr(v, 'to_py') else v) for k, v in value.items()}
    return value


def _response(body, status=200, content_type='text/html; charset=utf-8', **extra):
    return Response(body, status=status, headers={'Content-Type': content_type, **extra})


def _redirect(location, cookie_header=None):
    headers = {'Location': location}
    if cookie_header:
        headers['Set-Cookie'] = cookie_header
    return Response('', status=302, headers=headers)


def _login_page(error=''):
    root, main = layout('Owner login')
    shell = node(main, 'div', class_='auth-shell')
    card = node(shell, 'section', class_='card auth-card')
    node(card, 'div', 'PP', class_='auth-logo')
    node(card, 'p', 'Owner access', class_='eyebrow')
    node(card, 'h1', 'Welcome back')
    node(card, 'p', 'Sign in to review invoices, approve reminders, and stay on top of receivables.')
    if error:
        node(card, 'div', error, class_='alert', role='alert')
    form = node(card, 'form', method='post', action='/login', class_='auth-form')
    email = node(form, 'label', class_='field')
    node(email, 'span', 'Email address', class_='field-label')
    node(email, 'input', name='email', type='email', autocomplete='username', required='required', class_='input')
    password = node(form, 'label', class_='field')
    node(password, 'span', 'Password', class_='field-label')
    node(password, 'input', name='password', type='password', autocomplete='current-password', required='required', class_='input')
    node(form, 'button', 'Sign in to dashboard', class_='button-primary')
    return render(root)


def _env_value(env, name, default=''):
    try:
        value = getattr(env, name)
    except AttributeError:
        return default
    return value if value is not None else default


async def _public_settings(db, env):
    rows = await db.all('SELECT business_name, reply_to_email, upi_id FROM business_settings WHERE id = 1')
    row = dict(rows[0]) if rows else {}
    return {
        'business_name': row.get('business_name') or _env_value(env, 'BUSINESS_NAME', 'PayPromise'),
        'reply_to': row.get('reply_to_email') or _env_value(env, 'REPLY_TO_EMAIL'),
        'qr_provider_url': _env_value(env, 'QR_PROVIDER_URL'),
        'upi_id': row.get('upi_id') or _env_value(env, 'UPI_ID'),
    }


def _delivery_settings(env):
    api_key = _env_value(env, 'RESEND_API_KEY')
    dry_run = str(_env_value(env, 'DRY_RUN', 'false')).lower() in ('1', 'true', 'yes')
    return {
        'dry_run': dry_run or not bool(api_key),
        'api_key': api_key,
        'from_address': _env_value(env, 'FROM_ADDRESS'),
        'business_name': _env_value(env, 'BUSINESS_NAME', 'PayPromise'),
        'reply_to': _env_value(env, 'REPLY_TO_EMAIL'),
    }


class Default(WorkerEntrypoint):
    async def greet(self, name):
        return f"Hello, {name or 'World'}! PayPromise is connected."

    async def fetch(self, request):
        from js import URL
        path = URL.new(request.url).pathname
        db = D1Database(self.env.DB) if hasattr(self.env, 'DB') else None
        if path == '/health':
            return Response.json({'service': 'paypromise-python', 'status': 'ok'})
        if path == '/login' and request.method == 'GET':
            return _response(_login_page())
        if path == '/login' and request.method == 'POST' and db:
            form = _form_values(await request.form_data())
            try:
                session, csrf, _ = await login(db, form.get('email', ''), form.get('password', ''), ip=request.headers.get('CF-Connecting-IP', 'unknown'))
                return _redirect('/dashboard', f'session={session}.{csrf}; Max-Age=1209600; Path=/; HttpOnly; Secure; SameSite=Lax')
            except (PermissionError, ValueError) as exc:
                return _response(_login_page(str(exc)), status=401)
        if (path.startswith('/p/') or path.startswith('/stop/')) and db:
            parts = path.strip('/').split('/')
            invoice_id = parts[1] if len(parts) > 1 else ''
            store = InvoiceStore(db)
            try:
                if path.startswith('/stop/'):
                    if request.method not in ('GET', 'POST'):
                        return Response('Method not allowed', status=405)
                    invoice = await store.get_public(invoice_id)
                    settings = await _public_settings(db, self.env)
                    if request.method == 'GET':
                        return _response(public_invoice_page(invoice, settings, 'Use the button below to stop future reminders.'))
                    await enforce_rate_limit(db, 'public-stop:' + request.headers.get('CF-Connecting-IP', 'unknown') + ':' + invoice_id, 5)
                    await store.stop_reminders(invoice_id)
                    invoice = await store.get_public(invoice_id)
                    return _response(public_invoice_page(invoice, settings, 'Future reminders have been stopped.'))
                if len(parts) == 3 and parts[2] == 'reply':
                    if request.method == 'GET':
                        return _redirect('/p/' + invoice_id)
                    if request.method != 'POST':
                        return Response('Method not allowed', status=405)
                    await enforce_rate_limit(db, 'public-reply:' + request.headers.get('CF-Connecting-IP', 'unknown') + ':' + invoice_id, 10)
                    form = _form_values(await request.form_data())
                    await store.reply(invoice_id, form.get('kind', ''), str(form.get('note', '')).strip())
                    invoice = await store.get_public(invoice_id)
                    settings = await _public_settings(db, self.env)
                    return _response(public_invoice_page(invoice, settings, 'Your update was sent to the owner.'))
                if request.method != 'GET':
                    return Response('Method not allowed', status=405)
                invoice = await store.get_public(invoice_id)
                if invoice['status'] == 'draft':
                    return Response('Not found', status=404)
                return _response(public_invoice_page(invoice, await _public_settings(db, self.env)))
            except PermissionError as exc:
                return Response(str(exc), status=429)
            except ValueError:
                return Response('Invoice not found or this action is no longer available.', status=404)
        if path.startswith('/mcp/') and request.method == 'POST' and db:
            try:
                account = await account_from_mcp(db, path.rsplit('/', 1)[-1], ip=request.headers.get('CF-Connecting-IP', 'unknown'))
            except PermissionError as exc:
                return Response.json({'error': str(exc)}, status=429)
            if not account:
                return Response.json({'error': 'Unauthorized'}, status=401)
            try:
                payload = _form_values(await request.json())
                if not isinstance(payload, dict):
                    raise ValueError('Provide a JSON-RPC request object.')
                # MCP uses JSON-RPC 2.0. Keep the older direct {tool, ...} shape
                # working for existing service-binding callers.
                if payload.get('jsonrpc') == '2.0':
                    response = await handle_rpc(InvoiceStore(db, account['id']), payload)
                    if response is None:
                        return Response('', status=202)
                    return Response.json(response)
                result = await call_tool(InvoiceStore(db, account['id']), payload.pop('tool', ''), payload)
                return Response.json(result)
            except (ValueError, TypeError) as exc:
                return Response.json({'error': str(exc)}, status=400)
        if path == '/dashboard' or path.startswith('/dashboard/'):
            if not db:
                return Response('Database is not configured.', status=503)
            session_cookie = _cookie(request, 'session')
            raw_session, _, csrf_token = session_cookie.partition('.')
            session = await session_account(db, raw_session)
            if not session:
                return _redirect('/login')
            store = InvoiceStore(db, session['account_id'])
            if request.method == 'GET':
                if path == '/dashboard':
                    return _response(await dashboard_page(store, csrf_token=csrf_token))
                return _response(await invoice_page(store, path.split('/')[2], csrf_token=csrf_token))
            if request.method == 'POST':
                form = _form_values(await request.form_data())
                if not await check_csrf(session, form.get('csrf', '')):
                    return Response('Invalid CSRF token.', status=403)
                bits = path.strip('/').split('/')
                try:
                    location = await dashboard_action(store, bits[1], bits[2], form)
                    return _redirect(location)
                except (ValueError, PermissionError) as exc:
                    return Response(str(exc), status=400)
        if path == '/':
            return Response('PayPromise Python Worker. The application logic runs in Python.')
        return Response('Not found', status=404)

    async def scheduled(self, controller, env, ctx):
        """Process at most one due reminder per account per cron invocation."""
        # Cloudflare's Python scheduled invocation may provide no environment
        # argument even though HTTP fetches expose the same bindings as
        # self.env. Use the invocation environment when present and fall back
        # to the WorkerEntrypoint environment for deployed cron triggers.
        runtime_env = env or self.env
        db = D1Database(runtime_env.DB)
        base_url = _env_value(runtime_env, 'PUBLIC_BASE_URL').rstrip('/')
        settings = _delivery_settings(runtime_env)
        accounts = await db.all('SELECT id FROM accounts WHERE disabled = 0')
        for account in accounts:
            store = InvoiceStore(db, account['id'])
            resolve_links = lambda invoice_id, base=base_url: {
                'pay_link': f'{base}/p/{invoice_id}',
                'stop_link': f'{base}/stop/{invoice_id}',
            }
            await process_due(store, settings, resolve_links)

    async def call_tool(self, name, arguments_json):
        # This method is for the Worker service binding. No HTTP route calls it.
        if not hasattr(self.env, 'DB'):
            return json.dumps({'error': 'The D1 database is not configured.'})
        try:
            args = json.loads(arguments_json)
            if not isinstance(args, dict):
                raise ValueError('Provide tool arguments as an object.')
            token = args.pop('mcp_token', '')
            db = D1Database(self.env.DB)
            account = await account_from_mcp(db, token)
            if not account:
                raise PermissionError('Unauthorized MCP token.')
            result = await call_tool(InvoiceStore(db, account['id']), name, args)
            return json.dumps(result)
        except (ValueError, TypeError, PermissionError) as exc:
            return json.dumps({'error': str(exc)})

"""Cloudflare Python Worker entry point."""
import json
from workers import WorkerEntrypoint, Response
from store import D1Database, InvoiceStore
from tool_logic import call_tool
from mcp import handle_rpc
from dashboard import layout, node, render, dashboard_page, invoice_page, dashboard_action
from security import login, session_account, check_csrf, account_from_mcp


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
    node(main, 'h1', 'Owner login')
    if error:
        node(main, 'p', error)
    form = node(main, 'form', method='post', action='/login')
    node(form, 'label', 'Email')
    node(form, 'input', name='email', type='email', autocomplete='username', required='required')
    node(form, 'label', 'Password')
    node(form, 'input', name='password', type='password', autocomplete='current-password', required='required')
    node(form, 'button', 'Sign in')
    return render(root)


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

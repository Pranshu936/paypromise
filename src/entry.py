"""Cloudflare Python Worker entry point."""
import json
from workers import WorkerEntrypoint, Response
from store import D1Database, InvoiceStore
from tool_logic import call_tool


class Default(WorkerEntrypoint):
    async def greet(self, name):
        return f"Hello, {name or 'World'}! PayPromise is connected."

    async def fetch(self, request):
        from js import URL
        path = URL.new(request.url).pathname
        if path == '/health':
            return Response.json({'service': 'paypromise-python', 'status': 'ok'})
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
            result = await call_tool(InvoiceStore(D1Database(self.env.DB)), name, args)
            return json.dumps(result)
        except (ValueError, TypeError) as exc:
            return json.dumps({'error': str(exc)})

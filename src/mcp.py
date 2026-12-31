"""Small JSON-RPC MCP surface for Claude and other MCP clients."""
import json

from tool_logic import call_tool

PROTOCOL_VERSION = '2025-03-26'

TOOLS = [
    {
        'name': 'create_invoice',
        'description': 'Create a draft invoice. The owner must approve it before reminders start.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'number': {'type': 'string'},
                'client_name': {'type': 'string'},
                'client_email': {'type': 'string'},
                'client_phone': {'type': 'string'},
                'amount': {'type': 'string', 'description': 'Amount in rupees, with up to two decimals.'},
                'issue_date': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'due_date': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'description': {'type': 'string'},
            },
            'required': ['client_name', 'amount', 'due_date'],
        },
    },
    {
        'name': 'list_invoices',
        'description': 'List this owner account\'s invoices.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'status': {'type': 'string'},
                'overdue_only': {'type': 'boolean'},
            },
        },
    },
    {
        'name': 'get_replies',
        'description': 'Read client replies for this owner account.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'invoice_id': {'type': 'string'},
                'since': {'type': 'string', 'description': 'ISO timestamp with timezone.'},
            },
        },
    },
    {
        'name': 'update_followups',
        'description': 'Replace reminders on a draft invoice for owner review.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'invoice_id': {'type': 'string'},
                'followups': {'type': 'array'},
            },
            'required': ['invoice_id', 'followups'],
        },
    },
    {
        'name': 'mark_paid',
        'description': 'Mark an invoice paid in this owner account.',
        'inputSchema': {
            'type': 'object',
            'properties': {'invoice_id': {'type': 'string'}, 'note': {'type': 'string'}},
            'required': ['invoice_id'],
        },
    },
]


def _error(request_id, code, message):
    return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}


async def handle_rpc(store, payload):
    if not isinstance(payload, dict) or payload.get('jsonrpc') != '2.0' or not isinstance(payload.get('method'), str):
        return _error(payload.get('id') if isinstance(payload, dict) else None, -32600, 'Invalid Request')
    request_id = payload.get('id')
    method = payload['method']
    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {'tools': {}},
            'serverInfo': {'name': 'paypromise', 'version': '0.2.0'},
        }}
    if request_id is None:
        return None
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {}}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {'tools': TOOLS}}
    if method == 'tools/call':
        params = payload.get('params') or {}
        name, arguments = params.get('name'), params.get('arguments') or {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _error(request_id, -32602, 'tools/call requires a tool name and object arguments')
        result = await call_tool(store, name, arguments)
        is_error = isinstance(result, dict) and 'error' in result
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {
            'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}],
            'isError': is_error,
        }}
    return _error(request_id, -32601, f'Method not found: {method}')

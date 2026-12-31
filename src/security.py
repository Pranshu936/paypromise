"""Account authentication, session cookies, CSRF, and MCP-link security."""
import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from domain import stamp, utc_now
from store import new_id

SESSION_DAYS = 14
LOGIN_LIMIT = 10
MCP_LIMIT = 120
WINDOW_SECONDS = 60


class BootstrapAlreadyComplete(RuntimeError):
    """Raised when the one-time initial account has already been provisioned."""


def _b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def _hash_secret(secret):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', secret.encode(), salt, 210_000)
    return 'pbkdf2$210000$%s$%s' % (_b64(salt), _b64(digest))


def verify_secret(secret, encoded):
    try:
        scheme, rounds, salt, expected = encoded.split('$')
        if scheme != 'pbkdf2':
            return False
        raw_salt = base64.urlsafe_b64decode(salt + '=' * (-len(salt) % 4))
        actual = hashlib.pbkdf2_hmac('sha256', secret.encode(), raw_salt, int(rounds))
        return hmac.compare_digest(_b64(actual), expected)
    except (ValueError, TypeError):
        return False


def new_secret():
    return _b64(secrets.token_bytes(32))


def secret_key(secret):
    """Return a non-secret lookup key for a high-entropy bearer secret."""
    return secret[:16]


def _changes(result):
    if not isinstance(result, dict):
        return None
    meta = result.get('meta')
    if isinstance(meta, dict) and isinstance(meta.get('changes'), int):
        return meta['changes']
    if isinstance(result.get('changes'), int):
        return result['changes']
    return None


async def create_account(db, email, password, now=None, first_only=False):
    if not isinstance(email, str) or '@' not in email or not isinstance(password, str) or len(password) < 12:
        raise ValueError('Use a valid email and a password of at least 12 characters.')
    now = now or utc_now()
    account_id, mcp_token = new_id(), new_secret()
    sql = 'INSERT INTO accounts (id,email,password_hash,mcp_token_hash,mcp_token_key,created_at) VALUES (?,?,?,?,?,?)'
    args = (account_id, email.strip().lower(), _hash_secret(password), _hash_secret(mcp_token), secret_key(mcp_token), stamp(now))
    if first_only:
        # A single conditional INSERT is the atomic bootstrap gate. Concurrent
        # attempts cannot both pass the NOT EXISTS predicate in D1.
        sql = 'INSERT INTO accounts (id,email,password_hash,mcp_token_hash,mcp_token_key,created_at) SELECT ?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM accounts)'
    result = await db.run(sql, args)
    if first_only and _changes(result) != 1:
        raise BootstrapAlreadyComplete('The initial owner account is already provisioned.')
    return account_id, mcp_token


async def rotate_mcp_secret(db, email, password):
    """Rotate an account's MCP secret after verifying its owner password."""
    rows = await db.all('SELECT id, password_hash FROM accounts WHERE email = ? COLLATE NOCASE AND disabled = 0', (email.strip(),))
    if not rows or not verify_secret(password, rows[0]['password_hash']):
        raise PermissionError('Invalid email or password.')
    mcp_token = new_secret()
    result = await db.run('UPDATE accounts SET mcp_token_hash = ?, mcp_token_key = ? WHERE id = ?',
                          (_hash_secret(mcp_token), secret_key(mcp_token), rows[0]['id']))
    if _changes(result) != 1:
        raise RuntimeError('MCP secret rotation did not update the account.')
    return mcp_token


async def login(db, email, password, now=None, ip='unknown'):
    now = now or utc_now()
    await enforce_rate_limit(db, 'login:' + ip, LOGIN_LIMIT, now)
    rows = await db.all('SELECT * FROM accounts WHERE email = ? COLLATE NOCASE AND disabled = 0', (email.strip(),))
    if not rows or not verify_secret(password, rows[0]['password_hash']):
        raise PermissionError('Invalid email or password.')
    account = rows[0]
    raw_session, raw_csrf = new_secret(), new_secret()
    expires = now + timedelta(days=SESSION_DAYS)
    await db.run('INSERT INTO sessions (id,account_id,session_token_hash,csrf_token_hash,created_at,expires_at,last_seen_at) VALUES (?,?,?,?,?,?,?)',
                 (new_id(), account['id'], _hash_secret(raw_session), _hash_secret(raw_csrf), stamp(now), stamp(expires), stamp(now)))
    return raw_session, raw_csrf, account['id']


async def session_account(db, raw_session, now=None):
    if not raw_session:
        return None
    rows = await db.all('SELECT s.*, a.email, a.disabled FROM sessions s JOIN accounts a ON a.id = s.account_id WHERE a.disabled = 0 AND s.expires_at > ?',
                        (stamp(now or utc_now()),))
    for row in rows:
        if verify_secret(raw_session, row['session_token_hash']):
            return dict(row)
    return None


async def check_csrf(session, token):
    return bool(session and token and verify_secret(token, session['csrf_token_hash']))


async def account_from_mcp(db, token, now=None, ip='unknown'):
    now = now or utc_now()
    await enforce_rate_limit(db, 'mcp:' + ip, MCP_LIMIT, now)
    rows = await db.all('SELECT id, email, mcp_token_hash FROM accounts WHERE disabled = 0 AND mcp_token_key = ?', (secret_key(token),))
    # Accounts created before migration 0004 have no lookup key. Keep them
    # valid until they rotate their MCP secret.
    if not rows:
        rows = await db.all('SELECT id, email, mcp_token_hash FROM accounts WHERE disabled = 0 AND mcp_token_key IS NULL')
    for row in rows:
        if verify_secret(token, row['mcp_token_hash']):
            return {'id': row['id'], 'email': row['email']}
    return None


async def enforce_rate_limit(db, bucket, limit, now=None):
    now = now or utc_now()
    current = stamp(now)
    rows = await db.all('SELECT count, window_started_at FROM rate_limits WHERE bucket = ?', (bucket,))
    if rows:
        row = rows[0]
        age = (now - __import__('datetime').datetime.fromisoformat(row['window_started_at'].replace('Z', '+00:00'))).total_seconds()
        if age < WINDOW_SECONDS and row['count'] >= limit:
            raise PermissionError('Too many requests. Try again shortly.')
        if age < WINDOW_SECONDS:
            await db.run('UPDATE rate_limits SET count = count + 1 WHERE bucket = ?', (bucket,))
            return
    await db.run('INSERT INTO rate_limits (bucket,count,window_started_at) VALUES (?,?,?) ON CONFLICT(bucket) DO UPDATE SET count=1, window_started_at=excluded.window_started_at',
                 (bucket, 1, current))


def cookie(name, value, max_age=SESSION_DAYS * 86400):
    return f'{name}={value}; Max-Age={max_age}; Path=/; HttpOnly; Secure; SameSite=Lax'

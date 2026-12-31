"""Provision the first PayPromise owner against a remote D1 database."""
import argparse
import asyncio
import getpass
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from bootstrap import bootstrap_owner


def _sql_value(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _bind(sql, args):
    for value in args:
        sql = sql.replace('?', _sql_value(value), 1)
    return sql


def _find_changes(value):
    if isinstance(value, dict):
        meta = value.get('meta')
        if isinstance(meta, dict) and isinstance(meta.get('changes'), int):
            return meta['changes']
        if isinstance(value.get('changes'), int):
            return value['changes']
        for child in value.values():
            found = _find_changes(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_changes(child)
            if found is not None:
                return found
    return None


class WranglerD1Database:
    """Minimal DB adapter that lets create_account use Wrangler's D1 command."""

    def __init__(self, database, wrangler_command='npx wrangler'):
        self.database = database
        self.wrangler_command = shlex.split(wrangler_command)

    async def run(self, sql, args=()):
        output = self._execute(sql, args)
        changes = _find_changes(output)
        if changes is None:
            raise RuntimeError('Wrangler D1 result did not report affected rows.')
        return {'meta': {'changes': changes}}

    async def all(self, sql, args=()):
        output = self._execute(sql, args)
        results = _find_results(output)
        if results is None:
            raise RuntimeError('Wrangler D1 result did not contain query results.')
        return results

    def _execute(self, sql, args):
        command = _bind(sql, args)
        completed = subprocess.run(
            [*self.wrangler_command, 'd1', 'execute', self.database, '--remote',
             '--command', command, '--yes', '--json'],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        if completed.returncode:
            # Do not forward Wrangler output: it could include SQL or secrets
            # if the CLI changes its diagnostics format.
            raise RuntimeError(f'Wrangler D1 command failed with exit code {completed.returncode}.')
        try:
            return json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError('Wrangler returned an unreadable D1 result.') from exc


def _find_results(value):
    if isinstance(value, dict):
        if isinstance(value.get('results'), list):
            return value['results']
        for child in value.values():
            found = _find_results(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_results(child)
            if found is not None:
                return found
    return None


async def _run(args):
    password = getpass.getpass('Owner password (minimum 12 characters): ')
    confirmation = getpass.getpass('Confirm owner password: ')
    if password != confirmation:
        raise ValueError('Passwords do not match.')
    db = WranglerD1Database(args.database, args.wrangler)
    return await bootstrap_owner(db, args.email, password)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Provision the first PayPromise owner account.')
    parser.add_argument('--remote', action='store_true', required=True,
                        help='Required safety acknowledgement: target remote production D1.')
    parser.add_argument('--email', required=True, help='Owner email address.')
    parser.add_argument('--database', default=os.environ.get('PAYPROMISE_D1_DATABASE', 'paypromise-db'))
    parser.add_argument('--wrangler', default=os.environ.get('PAYPROMISE_WRANGLER', 'npx wrangler'),
                        help='Wrangler command, if not using the default npx wrangler.')
    args = parser.parse_args(argv)
    try:
        _, mcp_secret = asyncio.run(_run(args))
    except Exception as exc:
        print(f'Bootstrap failed: {exc}', file=sys.stderr)
        return 1
    # This is the only output containing the generated secret.
    print('MCP secret (save it now; shown once): ' + mcp_secret)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

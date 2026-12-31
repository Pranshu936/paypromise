"""Rotate a PayPromise MCP secret after verifying the owner password."""
import argparse
import asyncio
import getpass
import os
import sys

from bootstrap_owner import WranglerD1Database

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from security import rotate_mcp_secret


async def _run(args):
    password = getpass.getpass('Owner password: ')
    db = WranglerD1Database(args.database, args.wrangler)
    return await rotate_mcp_secret(db, args.email, password)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Rotate an owner MCP secret.')
    parser.add_argument('--remote', action='store_true', required=True,
                        help='Required safety acknowledgement: target remote production D1.')
    parser.add_argument('--email', required=True, help='Owner email address.')
    parser.add_argument('--database', default=os.environ.get('PAYPROMISE_D1_DATABASE', 'paypromise-db'))
    parser.add_argument('--wrangler', default=os.environ.get('PAYPROMISE_WRANGLER', 'npx wrangler'))
    args = parser.parse_args(argv)
    try:
        secret = asyncio.run(_run(args))
    except Exception as exc:
        print(f'Secret rotation failed: {exc}', file=sys.stderr)
        return 1
    print('New MCP secret (save it now; shown once): ' + secret)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""One-time owner bootstrap orchestration."""
from security import create_account


async def bootstrap_owner(db, email, password, now=None):
    """Create the first owner through the normal account-creation path."""
    return await create_account(db, email, password, now=now, first_only=True)

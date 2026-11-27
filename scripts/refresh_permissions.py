import asyncio

from app.db.session import AsyncSessionLocal, engine
from app.main import app
from app.permissions.catalog import discover_permissions, sync_permissions


async def main():
    try:
        catalog = discover_permissions(app)
        async with AsyncSessionLocal() as db:
            added = await sync_permissions(db, catalog.values())
            await db.commit()
        print(f"Discovered {len(catalog)} permissions. Added {len(added)} missing permission(s).")
        if added:
            print("Added: " + ", ".join(added))
        print("Existing permission details and role assignments were preserved.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

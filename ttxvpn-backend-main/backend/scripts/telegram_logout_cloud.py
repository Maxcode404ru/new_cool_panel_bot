import asyncio
import sys

import httpx

from app.config import settings
from app.database import AsyncSessionFactory
from app.services.runtime_settings import refresh_runtime_settings
from app.services.telegram_bots import CLOUD_API_URL


async def logout_technical_bot() -> int:
    try:
        async with AsyncSessionFactory() as db:
            await refresh_runtime_settings(db)
    except Exception:
        pass
    technical_token = settings.tech_bot_token.strip()
    if not technical_token:
        print("TECH_BOT_TOKEN is empty: there is no technical bot to log out.")
        return 1
    if technical_token == settings.bot_token.strip():
        print("TECH_BOT_TOKEN equals BOT_TOKEN: refusing to log out the main bot.")
        return 1

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(f"{CLOUD_API_URL}/bot{technical_token}/logOut")
    except httpx.HTTPError as exc:
        print(f"logOut request failed: {type(exc).__name__}")
        return 1

    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if response.status_code == 200 and payload.get("ok"):
        print(
            "The technical bot is logged out of the cloud Bot API. "
            "Set TECH_BOT_API_URL to the local server and restart the backend."
        )
        return 0
    description = str(payload.get("description") or "no description")[:200]
    print(f"logOut failed: HTTP {response.status_code}, {description}")
    return 1


def main() -> int:
    return asyncio.run(logout_technical_bot())


if __name__ == "__main__":
    sys.exit(main())

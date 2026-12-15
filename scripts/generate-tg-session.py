#!/usr/bin/env python3
"""One-time local helper to generate a Telethon StringSession and find your group ID.

Run once locally:
    pip install telethon
    python scripts/generate-tg-session.py

Copy the printed TG_SESSION_STRING and TG_GROUP into your GitHub Repository Secrets.
Nothing is written to disk.
"""

from __future__ import annotations

import asyncio
from telethon import TelegramClient
from telethon.sessions import StringSession

KEYWORDS = ("customs", "traffic", "spotting", "checkpoint", "woodlands", "tuas", "jb")


async def run() -> None:
    api_id = int(input("Enter TG_API_ID (from https://my.telegram.org): ").strip())
    api_hash = input("Enter TG_API_HASH (from https://my.telegram.org): ").strip()

    async with TelegramClient(StringSession(), api_id, api_hash) as client:
        session_str = client.session.save()
        print("\n=== COPY THIS INTO GITHUB SECRET: TG_SESSION_STRING ===")
        print(session_str)
        print("=======================================================\n")

        print("Matching groups in your account (copy the numeric ID into TG_GROUP):")
        found = 0
        async for dialog in client.iter_dialogs():
            name = dialog.name or ""
            if dialog.is_group or dialog.is_channel:
                if any(k in name.lower() for k in KEYWORDS):
                    print(f"  ID: {dialog.id}  |  Name: {name}")
                    found += 1
        if not found:
            print("  (No keyword match found — listing first 20 groups/channels instead)")
            shown = 0
            async for dialog in client.iter_dialogs():
                if dialog.is_group or dialog.is_channel:
                    print(f"  ID: {dialog.id}  |  Name: {dialog.name}")
                    shown += 1
                    if shown >= 20:
                        break


if __name__ == "__main__":
    asyncio.run(run())

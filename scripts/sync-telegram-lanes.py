#!/usr/bin/env python3
"""Read-only cloud sync from a Telegram checkpoint group to SG Alerts lane reports.

Runs in GitHub Actions (dispatched every 15 minutes via Cloudflare Cron).
Only reads messages from today (00:00 SGT onward), extracts strict lane codes
(WLFC, WLNFC, WRFC, WRNFC, TLFC, TLNFC, TRFC, TRNFC), anonymizes senders, and
POSTs new reports + sync heartbeat to https://sgalerts.com/api/lane-reports.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Iterable

import requests

SGT = timezone(timedelta(hours=8))
API_URL = os.environ.get(
    "LANE_REPORTS_API_URL", "https://sgalerts-lane-reports.sgalerts.workers.dev"
).strip()
USER_AGENT = "SGAlerts-LaneSync/1.0 (+https://sgalerts.com)"
MAX_FETCH_LIMIT = 200
MAX_MESSAGE_LENGTH = 180

VALID_CODES = {
    "WLFC": ("WL", "fc"),
    "WLNFC": ("WL", "nfc"),
    "WRFC": ("WR", "fc"),
    "WRNFC": ("WR", "nfc"),
    "TLFC": ("TL", "fc"),
    "TLNFC": ("TL", "nfc"),
    "TRFC": ("TR", "fc"),
    "TRNFC": ("TR", "nfc"),
}

# Match exact codes (WLNFC, TRFC, etc.) or single-space/hyphen variants (WL NFC, TR-FC)
CODE_PATTERN = re.compile(
    r"(?<![A-Z0-9])(W[LR]|T[LR])[\s\-]?(NFC|FC)(?![A-Z0-9])",
    re.IGNORECASE,
)

# Messages asking for updates rather than reporting an observation
QUESTION_PATTERN = re.compile(
    r"(\?|？|\b(?:ANY|GOT|HOW|STATUS|UPDATE|UPDATES|ASKING|CHECKING|IS\s+THERE|STILL\s+GOT|NOW\s+GOT|ANYONE)\b)",
    re.IGNORECASE,
)


def get_sgt_day_bounds(now: datetime | None = None) -> tuple[str, datetime]:
    """Return (YYYY-MM-DD, midnight_sgt_datetime) for the current SGT day."""
    current = (now or datetime.now(timezone.utc)).astimezone(SGT)
    midnight = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.strftime("%Y-%m-%d"), midnight


def hash_sender(sender_id: int | str | None, date_key: str) -> str:
    """Create a daily-rotating anonymous sender hash (no usernames/IDs stored)."""
    if sender_id is None or str(sender_id).strip() == "":
        return ""
    raw = f"{sender_id}|{date_key}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def parse_lane_codes(text: str | None) -> list[str]:
    """Extract unambiguous lane report codes from a Telegram message.

    Filters out:
    - Empty or long legend/announcement messages (>180 chars)
    - Questions (e.g. 'Woodlands any FC?', 'TRFC?')
    - Legend/reference messages with 3+ distinct codes or conflicting FC+NFC for the same lane
    """
    if not text:
        return []
    cleaned = " ".join(text.strip().split())
    if not cleaned or len(cleaned) > MAX_MESSAGE_LENGTH:
        return []
    if QUESTION_PATTERN.search(cleaned):
        return []

    found: list[str] = []
    seen: set[str] = set()
    for match in CODE_PATTERN.finditer(cleaned):
        code = f"{match.group(1).upper()}{match.group(2).upper()}"
        if code in VALID_CODES and code not in seen:
            seen.add(code)
            found.append(code)

    if not found or len(found) > 2:
        return []

    # Reject conflicting FC + NFC for the same lane in one message (e.g. 'WLFC / WLNFC')
    lanes_seen: dict[str, str] = {}
    for code in found:
        lane, status = VALID_CODES[code]
        if lane in lanes_seen and lanes_seen[lane] != status:
            return []
        lanes_seen[lane] = status

    return found


def build_ingest_payload(
    messages: Iterable[dict],
    date_key: str,
    day_start_ms: int,
    prev_last_msg_id: int = 0,
) -> dict:
    """Convert raw Telegram message dicts into the Worker's batch_ingest payload."""
    reports: list[dict] = []
    max_msg_id = int(prev_last_msg_id or 0)

    for msg in messages:
        msg_id = int(msg.get("id") or 0)
        if msg_id > max_msg_id:
            max_msg_id = msg_id
        ts_ms = int(msg.get("ts_ms") or 0)
        if ts_ms < day_start_ms:
            continue

        codes = parse_lane_codes(msg.get("text"))
        if not codes:
            continue

        sender_hash = hash_sender(msg.get("sender_id"), date_key)
        for idx, code in enumerate(codes):
            # Use a distinct synthetic msg_id offset only if a single message validly reports 2 lanes
            effective_msg_id = msg_id * 10 + idx if len(codes) > 1 and msg_id > 0 else msg_id
            reports.append(
                {
                    "code": code,
                    "ts": ts_ms,
                    "msg_id": effective_msg_id,
                    "sender_hash": sender_hash,
                }
            )

    reports.sort(key=lambda r: r["ts"])
    return {
        "mode": "batch_ingest",
        "last_tg_msg_id": max_msg_id,
        "reports": reports,
    }


def fetch_last_msg_id(api_url: str, secret: str) -> int:
    """Read today's last processed Telegram message ID from the Worker."""
    resp = requests.get(
        api_url,
        headers={
            "Authorization": f"Bearer {secret}",
            "User-Agent": USER_AGENT,
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    sync = data.get("sync") or {}
    return int(sync.get("last_tg_msg_id") or 0)


def post_ingest_batch(api_url: str, secret: str, payload: dict) -> dict:
    """Send parsed reports + heartbeat to the Cloudflare Worker."""
    resp = requests.post(
        api_url,
        headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        json=payload,
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


async def resolve_group_entity(client, group_ref: str):
    """Resolve a Telegram group by numeric ID, @username, or partial dialog title."""
    ref = group_ref.strip()
    if re.fullmatch(r"-?\d+", ref):
        return await client.get_entity(int(ref))
    if ref.startswith("@") or "t.me/" in ref:
        return await client.get_entity(ref)

    needle = ref.lower()
    async for dialog in client.iter_dialogs():
        if needle in (dialog.name or "").lower():
            return dialog.entity
    raise RuntimeError(f"Could not find Telegram group matching '{group_ref}'")


async def fetch_today_telegram_messages(
    api_id: int,
    api_hash: str,
    session_string: str,
    group_ref: str,
    day_start: datetime,
    min_id: int,
) -> list[dict]:
    """Connect read-only via Telethon StringSession and fetch today's new messages."""
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    collected: list[dict] = []
    async with TelegramClient(StringSession(session_string), api_id, api_hash) as client:
        entity = await resolve_group_entity(client, group_ref)
        async for msg in client.iter_messages(entity, limit=MAX_FETCH_LIMIT, min_id=min_id):
            if not msg or not msg.date:
                continue
            msg_dt = msg.date if msg.date.tzinfo else msg.date.replace(tzinfo=timezone.utc)
            if msg_dt < day_start:
                break
            collected.append(
                {
                    "id": msg.id,
                    "ts_ms": int(msg_dt.timestamp() * 1000),
                    "text": msg.message or "",
                    "sender_id": msg.sender_id,
                }
            )
    return collected


def main() -> int:
    api_id_raw = os.environ.get("TG_API_ID", "").strip()
    api_hash = os.environ.get("TG_API_HASH", "").strip()
    session_string = os.environ.get("TG_SESSION_STRING", "").strip()
    group_ref = os.environ.get("TG_GROUP", "").strip()
    ingest_secret = os.environ.get("LANE_INGEST_SECRET", "").strip()

    missing = [
        name
        for name, val in (
            ("TG_API_ID", api_id_raw),
            ("TG_API_HASH", api_hash),
            ("TG_SESSION_STRING", session_string),
            ("TG_GROUP", group_ref),
            ("LANE_INGEST_SECRET", ingest_secret),
        )
        if not val
    ]
    if missing:
        print(f"Skipping Telegram lane sync — missing secrets: {', '.join(missing)}")
        return 0

    date_key, day_start = get_sgt_day_bounds()
    day_start_ms = int(day_start.timestamp() * 1000)

    prev_last_msg_id = fetch_last_msg_id(API_URL, ingest_secret)
    messages = asyncio.run(
        fetch_today_telegram_messages(
            api_id=int(api_id_raw),
            api_hash=api_hash,
            session_string=session_string,
            group_ref=group_ref,
            day_start=day_start,
            min_id=prev_last_msg_id,
        )
    )

    payload = build_ingest_payload(
        messages=messages,
        date_key=date_key,
        day_start_ms=day_start_ms,
        prev_last_msg_id=prev_last_msg_id,
    )
    result = post_ingest_batch(API_URL, ingest_secret, payload)
    print(
        f"[{date_key} SGT] Scanned {len(messages)} msg(s), "
        f"parsed {len(payload['reports'])}, "
        f"ingested {result.get('ingested', 0)}, "
        f"skipped {result.get('skipped', 0)}, "
        f"last_msg_id={payload['last_tg_msg_id']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

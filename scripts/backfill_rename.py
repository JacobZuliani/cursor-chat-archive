#!/usr/bin/env python3
"""Backfill the <H:MMam/pm>-<slug>.md filename format into existing archive files.

For every chat file that is either still UUID-named or named with a plain slug
(no time prefix), this script inserts the `<H:MMam/pm>-` prefix using the chat's
start time extracted from the file header. UUID-named files additionally get an
AI-generated slug via one Anthropic call each.

Skips today's folder (active chats).

Requires ANTHROPIC_API_KEY only for UUID-named files.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _HAVE_ZONEINFO = True
except ImportError:
    _HAVE_ZONEINFO = False

BASE = Path(
    os.environ.get("CURSOR_CHAT_ARCHIVE_DIR", str(Path.home() / "cursor-chats"))
).expanduser()
MODEL = os.environ.get("CURSOR_CHAT_MODEL", "claude-haiku-4-5-20251001")
_TZ_NAME = os.environ.get("CURSOR_CHAT_TIMEZONE", "").strip()
_KEYCHAIN_SERVICE = os.environ.get("CURSOR_CHAT_KEYCHAIN_SERVICE", "").strip()
_KEYCHAIN_ACCOUNT = os.environ.get("CURSOR_CHAT_KEYCHAIN_ACCOUNT", "cursor-hooks")

UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.md$"
)
TIME_PREFIX_RE = re.compile(r"^\d{1,2}:\d{2}(am|pm)-", re.IGNORECASE)


def _resolve_tz():
    if _TZ_NAME and _HAVE_ZONEINFO:
        try:
            return ZoneInfo(_TZ_NAME)
        except Exception:
            return None
    return None


TZ = _resolve_tz()


def slugify(text, max_words=6):
    words = re.sub(r"[^a-z0-9\s]", "", text.lower()).split()[:max_words]
    return "-".join(words) or "untitled"


def format_time_prefix(dt):
    dt = dt.astimezone(TZ) if TZ is not None else dt.astimezone()
    return dt.strftime("%I:%M%p").lstrip("0").lower()


def extract_start_time(content, fallback_mtime):
    m = re.search(r"Started:\s*(\S+)", content)
    if m:
        try:
            return datetime.fromisoformat(m.group(1))
        except ValueError:
            pass
    return datetime.fromtimestamp(fallback_mtime).astimezone()


def get_api_key():
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key
    if _KEYCHAIN_SERVICE:
        try:
            r = subprocess.run(
                ["security", "find-generic-password",
                 "-a", _KEYCHAIN_ACCOUNT, "-s", _KEYCHAIN_SERVICE, "-w"],
                capture_output=True, text=True,
            )
            return r.stdout.strip()
        except Exception:
            return ""
    return ""


def ai_title(content, api_key):
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 30,
        "messages": [{
            "role": "user",
            "content": (
                "Give a short title (3-6 words) summarizing this chat. "
                "Reply with ONLY the title, no quotes or punctuation.\n\n" + content
            ),
        }],
    }).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["content"][0]["text"].strip()


def unique_path(parent, stem):
    p = parent / f"{stem}.md"
    i = 2
    while p.exists():
        p = parent / f"{stem}-{i}.md"
        i += 1
    return p


def process_file(f, api_key):
    name = f.name
    if f.is_symlink():
        return "symlink (skip)"
    if TIME_PREFIX_RE.match(name):
        return "already has time prefix"

    try:
        content = f.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"read error: {e}"

    start = extract_start_time(content[:2000], f.stat().st_mtime)
    prefix = format_time_prefix(start)

    if UUID_RE.match(name):
        if not api_key:
            return "uuid but no api key"
        try:
            title = ai_title(content[:4000], api_key)
            slug = slugify(title)
        except Exception as e:
            return f"api error: {e!r}"
    else:
        slug = name[:-3] if name.endswith(".md") else name

    new = unique_path(f.parent, f"{prefix}-{slug}")
    if new == f:
        return "unchanged"
    f.rename(new)
    return f"-> {new.name}"


def main():
    api_key = get_api_key()
    if not BASE.exists():
        print(f"Archive dir not found: {BASE}", file=sys.stderr)
        sys.exit(1)

    now = datetime.now()
    today = f"{now.month}-{now.day}-{now.strftime('%y')}"

    total = 0
    renamed = 0
    api_calls = 0

    for day in sorted(BASE.iterdir()):
        if not day.is_dir() or day.name == today:
            continue
        print(f"\n[{day.name}]")
        for f in sorted(day.iterdir()):
            if (not f.is_file()
                    or f.name.startswith((".", "_"))
                    or not f.name.endswith(".md")
                    or f.name.endswith(".thoughts.md")):
                continue
            total += 1
            was_uuid = bool(UUID_RE.match(f.name))
            result = process_file(f, api_key)
            if result.startswith("-> "):
                renamed += 1
            if was_uuid:
                api_calls += 1
                time.sleep(0.25)
            print(f"  {f.name} :: {result}")

    print(f"\nProcessed {total} files, renamed {renamed}, API calls: {api_calls}")


if __name__ == "__main__":
    main()

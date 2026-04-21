#!/usr/bin/env python3
"""Backfill AI-generated summaries into existing cursor-chat archive files.

Run this after installing cursor-chat-archive on an existing chat history, or
any time after `save-chat.py`'s summary logic has been updated. The script:

  - Walks every day folder under $CURSOR_CHAT_ARCHIVE_DIR (default ~/cursor-chats).
  - Skips today's folder (chats may still be active).
  - Skips files that already contain a "## Summary" heading.
  - Calls Anthropic once per remaining file to produce a Decided / Rejected /
    Open-questions summary and inserts it at the top of the chat.

Requires ANTHROPIC_API_KEY in the environment.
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

BASE = Path(
    os.environ.get("CURSOR_CHAT_ARCHIVE_DIR", str(Path.home() / "cursor-chats"))
).expanduser()
MODEL = os.environ.get("CURSOR_CHAT_MODEL", "claude-haiku-4-5-20251001")
_KEYCHAIN_SERVICE = os.environ.get("CURSOR_CHAT_KEYCHAIN_SERVICE", "").strip()
_KEYCHAIN_ACCOUNT = os.environ.get("CURSOR_CHAT_KEYCHAIN_ACCOUNT", "cursor-hooks")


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


def truncate(content, max_chars=12000):
    if len(content) <= max_chars:
        return content
    head = max(1000, max_chars // 4)
    tail = max_chars - head - 25
    return f"{content[:head]}\n\n[... truncated ...]\n\n{content[-tail:]}"


def gen_summary(content, api_key):
    prompt = (
        "You are reviewing a chat transcript between a developer and an AI coding "
        "assistant. Produce a markdown string with up to three sections, each using "
        "a bold label then a bullet list. Use these exact labels in this order, and "
        "OMIT any section that would be empty:\n"
        '  "**Decided:**" - concrete decisions that were made.\n'
        '  "**Rejected / considered:**" - approaches discussed and rejected, with reason if stated.\n'
        '  "**Open questions:**" - things deferred or unresolved.\n'
        "Keep bullets concise (one line each).\n"
        "Respond with ONLY the markdown (no prose, no code fences, no JSON).\n\n"
        "<transcript>\n" + truncate(content) + "\n</transcript>"
    )
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 800,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = json.loads(r.read())["content"][0]["text"].strip()
    raw = re.sub(r"^```(?:markdown)?\s*", "", raw)
    raw = re.sub(r"\s*```\s*$", "", raw)
    return raw.strip()


def insert_summary_at_top(content, summary):
    if re.search(r"^## Summary\b", content, flags=re.MULTILINE):
        return None
    match = re.search(r"^## ", content, flags=re.MULTILINE)
    if not match:
        return content.rstrip() + "\n\n## Summary\n\n" + summary + "\n"
    split = match.start()
    header = content[:split].rstrip()
    body = content[split:]
    return f"{header}\n\n## Summary\n\n{summary}\n\n---\n\n{body}"


def main():
    api_key = get_api_key()
    if not api_key:
        print("No API key. Set ANTHROPIC_API_KEY.", file=sys.stderr)
        sys.exit(1)

    if not BASE.exists():
        print(f"Archive dir not found: {BASE}", file=sys.stderr)
        sys.exit(1)

    now = datetime.now()
    today = f"{now.month}-{now.day}-{now.strftime('%y')}"

    total, updated, skipped, errored = 0, 0, 0, 0

    for day in sorted(BASE.iterdir()):
        if not day.is_dir() or day.name == today:
            continue
        print(f"\n[{day.name}]")
        for f in sorted(day.iterdir()):
            if (not f.is_file() or f.is_symlink()
                    or f.name.startswith((".", "_"))
                    or not f.name.endswith(".md")
                    or f.name.endswith(".thoughts.md")):
                continue
            total += 1
            try:
                content = f.read_text(encoding="utf-8")
            except OSError as e:
                print(f"  {f.name} :: read error: {e}")
                errored += 1
                continue

            if re.search(r"^## Summary\b", content, flags=re.MULTILINE):
                print(f"  {f.name} :: already has summary")
                skipped += 1
                continue

            try:
                summary = gen_summary(content, api_key)
            except Exception as e:
                print(f"  {f.name} :: api error: {e!r}")
                errored += 1
                continue

            if not summary:
                print(f"  {f.name} :: empty summary returned")
                errored += 1
                continue

            new_content = insert_summary_at_top(content, summary)
            if new_content is None:
                skipped += 1
                continue

            f.write_text(new_content, encoding="utf-8")
            print(f"  {f.name} :: +summary ({len(summary)} chars)")
            updated += 1
            time.sleep(0.25)

    print(f"\nTotal: {total}  updated: {updated}  skipped: {skipped}  errored: {errored}")


if __name__ == "__main__":
    main()

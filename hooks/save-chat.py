#!/usr/bin/env python3
"""Cursor Agent hook that archives every chat to a markdown file with an
AI-generated title and structured end-of-session summary.

Configuration (environment variables):
  ANTHROPIC_API_KEY              Required. Used for title + summary generation.
  CURSOR_CHAT_ARCHIVE_DIR        Where to store chats. Default: ~/cursor-chats
  CURSOR_CHAT_MODEL              Anthropic model id. Default: claude-haiku-4-5-20251001
  CURSOR_CHAT_TIMEZONE           IANA tz name for filename time prefix. Default: local time.
  CURSOR_CHAT_KEYCHAIN_SERVICE   Optional macOS Keychain service name to use instead of
                                 the ANTHROPIC_API_KEY env var.
  CURSOR_CHAT_KEYCHAIN_ACCOUNT   Keychain account (default: "cursor-hooks").

Register this script for Cursor Agent hooks via ~/.cursor/hooks.json.
See README.md for a ready-to-paste hooks config and an agent skill that
teaches the agent how to consult the archive.
"""

import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _HAVE_ZONEINFO = True
except ImportError:
    _HAVE_ZONEINFO = False


# -------- Config --------

ARCHIVE_DIR = Path(
    os.environ.get("CURSOR_CHAT_ARCHIVE_DIR", str(Path.home() / "cursor-chats"))
).expanduser()
MODEL = os.environ.get("CURSOR_CHAT_MODEL", "claude-haiku-4-5-20251001")
_TZ_NAME = os.environ.get("CURSOR_CHAT_TIMEZONE", "").strip()
_KEYCHAIN_SERVICE = os.environ.get("CURSOR_CHAT_KEYCHAIN_SERVICE", "").strip()
_KEYCHAIN_ACCOUNT = os.environ.get("CURSOR_CHAT_KEYCHAIN_ACCOUNT", "cursor-hooks")


def _resolve_tz():
    if _TZ_NAME and _HAVE_ZONEINFO:
        try:
            return ZoneInfo(_TZ_NAME)
        except Exception:
            return None
    return None


TZ = _resolve_tz()


# -------- Helpers --------

UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.md$"
)


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(text, max_words=6):
    words = re.sub(r"[^a-z0-9\s]", "", text.lower()).split()[:max_words]
    return "-".join(words) or "untitled"


def day_folder():
    today = datetime.now()
    return ARCHIVE_DIR / f"{today.month}-{today.day}-{today.strftime('%y')}"


def extract_start_time(content):
    match = re.search(r"Started:\s*(\S+)", content)
    if match:
        try:
            return datetime.fromisoformat(match.group(1))
        except ValueError:
            pass
    return datetime.now().astimezone()


def format_time_prefix(dt):
    dt = dt.astimezone(TZ) if TZ is not None else dt.astimezone()
    return dt.strftime("%I:%M%p").lstrip("0").lower()


def append_block(path, heading, text, meta_lines=None):
    with path.open("a", encoding="utf-8") as file:
        file.write(f"## {heading}\n\n")
        file.write(f"_Saved: {now()}_\n")
        if meta_lines:
            for line in meta_lines:
                file.write(f"{line}\n")
        file.write("\n")
        file.write(text.strip())
        file.write("\n\n")


def thoughts_path_for(chat_file):
    real = chat_file.resolve() if chat_file.is_symlink() else chat_file
    return real.with_suffix(".thoughts.md")


# -------- API key + Anthropic calls --------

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


def truncate_for_api(content, max_chars):
    if len(content) <= max_chars:
        return content
    head = max(1000, max_chars // 4)
    tail_chars = max_chars - head - 25
    return f"{content[:head]}\n\n[... truncated ...]\n\n{content[-tail_chars:]}"


def call_anthropic(prompt, max_tokens, api_key):
    body = json.dumps({
        "model": MODEL,
        "max_tokens": max_tokens,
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
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["content"][0]["text"].strip()


def gen_title(content, api_key):
    prompt = (
        "Give a short title (3-6 words) summarizing this chat. "
        "Reply with ONLY the title, no quotes or punctuation.\n\n"
        + truncate_for_api(content, 4000)
    )
    return call_anthropic(prompt, 30, api_key)


def gen_title_and_summary(content, api_key):
    prompt = (
        "You are reviewing a chat transcript between a developer and an AI coding "
        "assistant. Produce a JSON object with exactly these keys:\n"
        '  - "title": 3-6 word title summarizing the chat (no quotes, no punctuation).\n'
        '  - "summary": markdown string with up to three sections, each using a bold '
        'label then a bullet list. Use these exact labels in this order, and OMIT any '
        'section that would be empty:\n'
        '      "**Decided:**" - concrete decisions that were made.\n'
        '      "**Rejected / considered:**" - approaches discussed and rejected, with reason if stated.\n'
        '      "**Open questions:**" - things deferred or unresolved.\n'
        "    Keep bullets concise (one line each).\n"
        "Respond with ONLY the JSON object (no prose, no code fences).\n\n"
        "<transcript>\n" + truncate_for_api(content, 12000) + "\n</transcript>"
    )
    raw = call_anthropic(prompt, 800, api_key).strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```\s*$", "", raw)
    data = json.loads(raw)
    return (data.get("title", "").strip(), data.get("summary", "").strip())


# -------- File transforms --------

def insert_summary_at_top(content, summary_markdown):
    if re.search(r"^## Summary\b", content, flags=re.MULTILINE):
        return None
    match = re.search(r"^## ", content, flags=re.MULTILINE)
    if not match:
        return content.rstrip() + "\n\n## Summary\n\n" + summary_markdown.strip() + "\n"
    split = match.start()
    header = content[:split].rstrip()
    body = content[split:]
    return f"{header}\n\n## Summary\n\n{summary_markdown.strip()}\n\n---\n\n{body}"


def perform_rename(chat_file, title, content=None):
    """Rename a UUID-named chat file to <H:MMam/pm>-<slug>.md, leave a symlink at the
    old UUID path so mid-session writes keep landing correctly, and carry the
    .thoughts.md companion along."""
    if chat_file.is_symlink() or not UUID_RE.match(chat_file.name):
        return None

    if content is None:
        try:
            content = chat_file.read_text(encoding="utf-8")
        except OSError:
            return None

    start_time = extract_start_time(content[:500])
    time_prefix = format_time_prefix(start_time)

    slug = slugify(title)
    new_path = chat_file.parent / f"{time_prefix}-{slug}.md"
    counter = 2
    while new_path.exists() and new_path != chat_file:
        new_path = chat_file.parent / f"{time_prefix}-{slug}-{counter}.md"
        counter += 1

    old_path = chat_file

    try:
        old_path.rename(new_path)
    except OSError:
        return None
    try:
        old_path.symlink_to(new_path.name)
    except OSError:
        new_path.rename(old_path)
        return None

    old_thoughts = old_path.with_suffix(".thoughts.md")
    new_thoughts = new_path.with_suffix(".thoughts.md")
    if old_thoughts.exists() and not old_thoughts.is_symlink():
        try:
            old_thoughts.rename(new_thoughts)
            try:
                old_thoughts.symlink_to(new_thoughts.name)
            except OSError:
                new_thoughts.rename(old_thoughts)
        except OSError:
            pass

    return new_path


def rename_with_ai_title(chat_file):
    if chat_file.is_symlink() or not UUID_RE.match(chat_file.name):
        return None
    api_key = get_api_key()
    if not api_key:
        return None
    try:
        content = chat_file.read_text(encoding="utf-8")
        title = gen_title(content, api_key)
    except Exception:
        return None
    return perform_rename(chat_file, title, content=content)


# -------- Hook dispatch --------

mode = sys.argv[1]
payload = json.load(sys.stdin)
output_folder = day_folder()
output_folder.mkdir(parents=True, exist_ok=True)

if mode == "session-start":
    session_id = payload["session_id"]
    path = output_folder / f"{session_id}.md"
    print(json.dumps({
        "env": {
            "CURSOR_CHAT_SESSION_ID": session_id,
            "CURSOR_CHAT_FILE": str(path),
        }
    }))

elif mode == "user":
    chat_file = Path(os.environ["CURSOR_CHAT_FILE"])
    session_id = os.environ["CURSOR_CHAT_SESSION_ID"]

    if not chat_file.exists():
        chat_file.write_text(
            f"# Cursor Chat\n\n"
            f"- Session: `{session_id}`\n"
            f"- Started: {now()}\n\n",
            encoding="utf-8",
        )

    meta_lines = []
    attachments = payload.get("attachments") or []
    if attachments:
        items = []
        for a in attachments:
            t = a.get("type", "attachment")
            p = a.get("file_path", "")
            if p:
                items.append(f"{t}:`{p}`")
        if items:
            meta_lines.append("_Attachments: " + ", ".join(items) + "_")

    append_block(chat_file, "User", payload["prompt"], meta_lines=meta_lines)
    print(json.dumps({"continue": True}))

elif mode == "assistant":
    chat_file = Path(os.environ["CURSOR_CHAT_FILE"])
    if chat_file.exists():
        append_block(chat_file, "Assistant", payload["text"])
    print("{}")

elif mode == "thought":
    chat_file = Path(os.environ.get("CURSOR_CHAT_FILE", ""))
    text = (payload.get("text") or "").strip()
    if chat_file.name and chat_file.exists() and text:
        thoughts = thoughts_path_for(chat_file)
        if not thoughts.exists():
            thoughts.write_text(
                f"# Thoughts for `{chat_file.name}`\n\n",
                encoding="utf-8",
            )
        duration_ms = payload.get("duration_ms")
        with thoughts.open("a", encoding="utf-8") as f:
            header = f"## {now()}"
            if duration_ms is not None:
                header += f"  ({duration_ms}ms)"
            f.write(f"{header}\n\n{text}\n\n")
    print("{}")

elif mode == "stop":
    chat_file = Path(os.environ.get("CURSOR_CHAT_FILE", ""))
    if (chat_file.name
            and chat_file.exists()
            and not chat_file.is_symlink()
            and UUID_RE.match(chat_file.name)):
        rename_with_ai_title(chat_file)
    print("{}")

elif mode == "session-end":
    chat_file = Path(os.environ["CURSOR_CHAT_FILE"])
    if not chat_file.exists():
        print("{}")
        sys.exit()

    title, summary = None, None
    content = ""
    api_key = get_api_key()
    if api_key:
        try:
            content = chat_file.read_text(encoding="utf-8")
        except OSError:
            content = ""
        if content:
            try:
                title, summary = gen_title_and_summary(content, api_key)
            except Exception:
                try:
                    title = gen_title(content, api_key)
                except Exception:
                    pass

    with chat_file.open("a", encoding="utf-8") as file:
        file.write("---\n\n")
        file.write(f"Ended: {now()}\n\n")

    if summary:
        target = chat_file.resolve() if chat_file.is_symlink() else chat_file
        try:
            updated = insert_summary_at_top(
                target.read_text(encoding="utf-8"), summary
            )
            if updated is not None:
                target.write_text(updated, encoding="utf-8")
        except OSError:
            pass

    if chat_file.is_symlink():
        chat_file.unlink()
        uuid_thoughts = chat_file.with_suffix(".thoughts.md")
        if uuid_thoughts.is_symlink():
            uuid_thoughts.unlink()
    elif title:
        perform_rename(chat_file, title, content=content or None)

    print("{}")

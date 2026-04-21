<div align="center">

# cursor-chat-archive

### Give your AI coding agent a memory.

Every Cursor Agent chat you have is archived as a local markdown file with an AI‑generated summary at the top. A companion skill teaches the agent how to consult this archive the next time you ask *"why is this written this way?"*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![Cursor Hooks](https://img.shields.io/badge/Cursor-Hooks-7c3aed)](https://cursor.com/docs/agent/third-party-hooks)

**[Install](#install)** · **[How it works](#how-it-works)** · **[Example output](#what-an-archived-chat-looks-like)** · **[Configuration](#configuration)**

</div>

---

## The problem

Huge amounts of reasoning about your codebase now lives inside AI chats — alternatives considered, tradeoffs weighed, constraints that would have justified a code comment but got skipped because *"we just talked about it."*

By default that context evaporates. The chat UI holds a session or two, and future agent sessions can't see any of it. The next time you ask the agent *"why is this function written this way?"* or *"what did we decide about X last week?"*, it has no idea.

## What this gives you

A persistent, local, grep‑able memory for Cursor Agent. Three things happen automatically after you install:

### 1. Every chat is archived

Every Cursor Agent session is written to a markdown file as it happens. Files are named like `2:30pm-refactoring-parallel-map-loops.md` and organized by day under `~/cursor-chats/`.

### 2. Every chat ends with a structured summary

When a session ends, a single Claude Haiku call produces a three‑section summary — **Decided / Rejected or considered / Open questions** — which is inserted at the top of the file. Usually the first ~50 lines of a chat file are now enough to answer any "what was decided, what was considered, what was left open" question.

### 3. A companion agent skill teaches Cursor how to use the archive

An agent skill is included in the repo (`skills/consult-chat-history/`). Once copied to `~/.cursor/skills/`, Cursor Agent automatically loads it when the task at hand sounds historical — "why was this done", "remember when we", "like we discussed last week" — and only then pays the context cost of grepping the archive. The skill teaches it to read just the summary block first, escalating to the full transcript or the raw reasoning file only when needed.

The net effect: the agent starts answering questions about past decisions instead of re‑deriving them.

---

## What an archived chat looks like

```markdown
# Cursor Chat

- Session: `681259c6-dcf4-4aa8-a29d-f1e3048b86de`
- Started: 2026-04-20T16:25:41-04:00

## Summary

**Decided:**
- Combined two separate loops over `node_tasks` and `nodes` into a single `zip` loop.
- Refactored `NodeDisconnected` to take a `node` instance and an optional `message`.
- Updated all 4 call sites to pass the node instance instead of a pre‑formatted string.

**Rejected / considered:**
- Keeping the original "node failure always wins" exception priority — deferred in favor of per‑index priority.

**Open questions:**
- Whether to run the full test suite before finalizing the changes.

---

## User

_Saved: 2026-04-20T16:25:41-04:00_
_Attachments: file:`/repo/client/src/_remote_parallel_map.py`_

@_remote_parallel_map.py:268-273 can these be combined into one loop?

## Assistant

_Saved: 2026-04-20T16:26:12-04:00_

...

---

Ended: 2026-04-20T16:42:58-04:00
```

A separate `<slug>.thoughts.md` file captures the agent's raw thinking blocks if present. These are large and noisy — the skill tells the agent to read them only when the summary and transcript don't answer the question.

---

## How it works

Cursor recently shipped a [hook system](https://cursor.com/docs/agent/third-party-hooks) that lets external scripts observe the agent loop. `cursor-chat-archive` registers six hooks, implemented in a single ~400‑line Python file with zero runtime dependencies beyond the standard library:

| Hook | Fires when | What happens |
|---|---|---|
| `sessionStart` | New chat opens | `CURSOR_CHAT_FILE` env var is set to `<today>/<uuid>.md`. |
| `beforeSubmitPrompt` | You hit send | A `## User` block with prompt text + attachment paths is appended. |
| `afterAgentResponse` | Agent finishes a message | A `## Assistant` block is appended. |
| `afterAgentThought` | Agent finishes a thinking block | The block is appended to the `.thoughts.md` companion. |
| `stop` | Agent turn ends | If the file is still UUID‑named, Haiku is asked for a title and the file is renamed to `<H:MMam/pm>-<slug>.md`. A symlink is left at the old UUID path so mid‑session writes keep working. |
| `sessionEnd` | Chat closes | One Haiku call produces both a title and a structured summary. Summary is inserted at the top; `Ended: <timestamp>` is appended. If the rename didn't happen during `stop`, it happens here. |

The symlink trick is what makes mid‑session renames safe. `CURSOR_CHAT_FILE` is set once by `sessionStart` and cannot be updated mid‑session; leaving a symlink at the old UUID path keeps append operations transparent to the rest of the hook chain.

### Cost

A typical day of heavy usage is 30–50 chats, each producing two Haiku calls (one for the title at first `stop`, one for the combined title + summary at `sessionEnd`). At Haiku pricing that's on the order of **a few cents per month**. Backfilling several hundred existing chats costs under a dollar.

---

## Install

Prerequisites: Cursor 1.7+, Python 3.9+, an [Anthropic API key](https://console.anthropic.com/).

```bash
git clone https://github.com/JacobZuliani/cursor-chat-archive.git
cd cursor-chat-archive
```

**1. Install the hook script.**

```bash
mkdir -p ~/.cursor/hooks
cp hooks/save-chat.py ~/.cursor/hooks/save-chat.py
chmod +x ~/.cursor/hooks/save-chat.py
```

**2. Register the hooks.** If you already have a `~/.cursor/hooks.json`, merge the `"hooks"` keys from `hooks.example.json` into yours.

```bash
cp hooks.example.json ~/.cursor/hooks.json
```

**3. Install the companion agent skill** *(recommended — this is the whole "agent can read its own past chats" half of the project).*

```bash
mkdir -p ~/.cursor/skills/consult-chat-history
cp skills/consult-chat-history/SKILL.md ~/.cursor/skills/consult-chat-history/SKILL.md
```

**4. Expose your API key to Cursor's subprocesses.** Add the line below to `~/.zshrc` or `~/.bashrc` and restart Cursor:

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

Done. Start a new Cursor Agent chat and you'll see a file appear in `~/cursor-chats/<today>/<uuid>.md`. When the chat ends it will be renamed to `<time>-<slug>.md` with a summary at the top.

### Already have a chat history?

If you've been running an earlier version of this system (or a similar home‑rolled setup), the included backfill scripts will bring existing files into the current format:

```bash
# Rename any UUID-named or unprefixed files to <H:MMam/pm>-<slug>.md.
# Calls Anthropic only for UUID-named files needing an AI-generated slug.
python3 scripts/backfill_rename.py

# Insert "## Summary" blocks at the top of files that don't have one.
# One Haiku call per file.
python3 scripts/backfill_summaries.py
```

Both scripts skip today's folder so they don't race with active chats.

---

## Configuration

All configuration is via environment variables read by the hook script at invocation time:

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | *(required)* | API key used for title + summary generation. |
| `CURSOR_CHAT_ARCHIVE_DIR` | `~/cursor-chats` | Where to write archive files. |
| `CURSOR_CHAT_MODEL` | `claude-haiku-4-5-20251001` | Anthropic model to use. |
| `CURSOR_CHAT_TIMEZONE` | *local time* | IANA zone name for filename time prefix (e.g. `America/New_York`). |
| `CURSOR_CHAT_KEYCHAIN_SERVICE` | *(empty)* | macOS only. If set, reads API key from Keychain as a fallback. |
| `CURSOR_CHAT_KEYCHAIN_ACCOUNT` | `cursor-hooks` | Keychain account name used with the above. |

If you change `CURSOR_CHAT_ARCHIVE_DIR`, also update the paths inside `~/.cursor/skills/consult-chat-history/SKILL.md` so the agent's search commands point at the right place.

---

## Limitations

- **Depends on session boundaries.** If Cursor crashes or is force‑quit, `sessionEnd` never fires. `stop` usually still ran and produced the title; just the summary will be missing. Re‑run `backfill_summaries.py` periodically to catch these.
- **Chats go stale.** The archive reflects code state at the time of the chat, not current state. The skill includes explicit instructions not to treat old chat content as authoritative about current code.
- **No encryption at rest.** Files are plain markdown on disk. If you discuss sensitive data in Cursor, consider filesystem‑level encryption.
- **Single‑user only.** There is no team/collab story; the archive lives entirely on your machine.

---

## Contributing

Issues and pull requests welcome. This started as a personal tool and is deliberately small; if you think something is missing, open an issue before submitting a large PR so we can agree on scope.

## License

[MIT](LICENSE).

<div align="center">

Built with [Cursor Hooks](https://cursor.com/docs/agent/third-party-hooks) and [Anthropic Claude Haiku](https://www.anthropic.com/claude/haiku).

</div>

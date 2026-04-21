---
name: consult-chat-history
description: Look up prior Cursor chat transcripts archived locally to recover the reasoning, rejected alternatives, and user preferences behind existing code. Use when investigating why code is structured a certain way, before modifying recently-touched code, when the user references previous decisions ("like we discussed", "the old approach", "remember when we"), when reviewing a recent refactor, or before proposing a design that may have already been considered and rejected.
---

# Consult Chat History

Every Cursor chat is archived locally with an AI‑generated summary at the top. The archive contains the reasoning behind most non‑obvious decisions in the codebase — including rejected alternatives that aren't visible in code comments or git history. Consult it when the *why* matters, not the *what*.

> Edit the paths below to match your archive location if you use a non‑default `CURSOR_CHAT_ARCHIVE_DIR`. The examples assume `~/cursor-chats/`.

## Layout

```
~/cursor-chats/
├── 4-20-26/                                       # <month>-<day>-<YY>, no leading zeros
│   ├── 1:07pm-silencing-ack-transfer-and-input-logs.md
│   ├── 1:07pm-silencing-ack-transfer-and-input-logs.thoughts.md
│   ├── 6:22pm-caching-opportunities-for-firestore-reads.md
│   └── ...
└── 4-21-26/
    └── ...
```

- One folder per day.
- One primary chat file per chat: `<H:MMam/pm>-<slug>.md`. Time is the chat's start time; slug is an AI‑generated 3–6 word title.
- Optional companion file: `<H:MMam/pm>-<slug>.thoughts.md` containing the agent's raw thinking blocks (only present for chats with non‑trivial agent thoughts).
- Today's folder may contain active chats still named `<uuid>.md` — skip those; they're in progress.

## Chat file anatomy

A completed chat file has this structure:

```markdown
# Cursor Chat

- Session: `<uuid>`
- Started: <timestamp>

## Summary

**Decided:**
- <bullet>

**Rejected / considered:**
- <bullet>

**Open questions:**
- <bullet>

---

## User

_Saved: <timestamp>_
_Attachments: file:`/path/to/x.py`, rule:`my-rule.mdc`_   ← only if user attached files

<prompt text>

## Assistant

_Saved: <timestamp>_

<assistant final text>

... (alternating User/Assistant blocks) ...

---

Ended: <timestamp>
```

The **`## Summary` block sits at the top**, right after the header. It's auto‑generated at session end and distills the chat into concrete decisions, rejected approaches, and open questions. **Always read this section first** — it's usually enough to answer the question that sent you to the archive, and reading just the first ~50 lines of a chat gets you the whole thing.

## Thoughts companion

If `<chat>.thoughts.md` exists, it contains the agent's raw thinking blocks — multi‑thousand‑token streams of reasoning, exploratory hypotheses, and rejected paths that *didn't* make it into the final assistant messages.

Read the thoughts file only when:

- The main chat's summary doesn't explain *why* a decision was made, and you need the fuller reasoning chain.
- You're specifically trying to understand what alternatives were considered before the agent settled on its approach.
- The chat ended abruptly (no summary) and you need to reconstruct what was being considered.

Don't read thoughts files routinely — they're much larger than the transcripts and most of the signal is already in `## Summary` or the assistant messages.

## When to consult

Consult when:

- About to modify code that was touched recently (`git log` shows a commit in the last ~2 weeks) — the chat around that commit usually contains the reasoning.
- The code has a non‑obvious design choice not explained by comments.
- The user references prior decisions ("we discussed this", "the old approach", "why did we").
- Investigating a refactor or a revert — find what it replaced and why.
- About to propose a design that seems obvious; it may already have been considered and rejected.

Do **not** consult when:

- The task is a simple tweak with no historical dependency.
- You can answer from the current codebase alone.
- You'd just be sweeping the archive for context without a specific question.

## How to find relevant chats

Prefer filename search over content search — titles are descriptive enough for most lookups. Once you identify 1–2 relevant chats, read their `## Summary` block first, not the whole file.

### By date (most targeted)

```bash
# 1. Find when the file was touched
git log --oneline -10 -- <path>

# 2. Browse that day's chats (and ±1 day for conversations near midnight)
ls ~/cursor-chats/<M-D-YY>/
```

### By topic keyword

```bash
# Filename grep first (cheap, highly indicative)
rg --files ~/cursor-chats/ | rg -i <keyword>

# Content grep across all summary blocks (medium cost, high signal)
rg -A20 '^## Summary' ~/cursor-chats/ | rg -i <keyword>

# Full content grep only if the above don't match
rg -l <keyword> ~/cursor-chats/
```

Exclude `.thoughts.md` files from keyword searches unless you specifically want reasoning:

```bash
rg -g '!*.thoughts.md' <keyword> ~/cursor-chats/
```

### By recency

```bash
ls -t ~/cursor-chats/$(date +'%-m-%-d-%y')/
```

### Reading order once you've picked a chat

1. Read the first ~50 lines of the chat (covers the header and `## Summary` block).
2. If the summary answers the question, stop.
3. If not, read the full chat transcript.
4. If the transcript still doesn't explain *why*, check for a `.thoughts.md` companion and read the relevant section.

## Caveats

1. **Chats go stale.** The code state during a chat is not current state. Use chats for intent, not current facts about the code.
2. **Decisions can reverse.** Preferences sometimes change between chats. On conflict, prefer the more recent chat.
3. **Don't cite as authoritative.** Phrase findings as "based on a prior discussion around <date>", not "per the docs".
4. **Never write to the archive.** It's read‑only reference.
5. **Don't over‑consult.** One or two targeted reads per task. Don't dump whole files into context if you only need a section.

## Example workflows

- User: *"Refactor `foo.py` to use X."* → `git log foo.py` → find chats from those commit dates with "foo" in the title → read the `## Summary` block of the most relevant one.
- User: *"Why is the cluster grow loop written this way?"* → `rg --files ~/cursor-chats/ | rg -i 'grow|cluster'` → read `## Summary` of top match. If summary doesn't say *why*, open the corresponding `.thoughts.md`.
- User: *"Like we discussed last week, apply that pattern to Y."* → scan the last 5–7 day folders' filenames for anything matching Y, then read summaries.

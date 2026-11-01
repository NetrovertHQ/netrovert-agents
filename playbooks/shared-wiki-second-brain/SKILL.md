---
name: shared-wiki-second-brain
description: Use to give a team of AI agents one shared, self-maintaining memory (Karpathy's LLM-wiki pattern) - read before answering, file new facts after, and keep it fresh weekly.
---
# Shared wiki (second brain) for a team of agents

One folder of plain markdown that every agent on the same machine reads first and keeps updated. No vector DB, no RAG. Works well up to a few thousand pages.

## Layout
```
wiki/
├── index.md        <- entry point: one line per page + rules
├── log.md          <- append-only: "## [YYYY-MM-DD] action | what"
├── raw/            <- inbox for unprocessed drops (screenshots, links, notes)
│   └── done/       <- processed raw items
└── pages/
    ├── me.md            who the owner is, voice, rates, standing rules
    ├── proof-points.md  results and numbers to use in pitches (with source + date)
    ├── pipeline.md      active leads, calls, deadlines, status
    ├── people.md        active contacts (link a contacts file; don't duplicate)
    ├── decisions.md     dated decisions and why
    ├── bots.md          which agent owns what
    ├── files.md         map of important file paths
    └── projects/        one page per project
```
Copy `template/` to start.

## Rules for every agent
1. **Read first.** Before any task, read `index.md`, then only the pages you need. Don't re-scan the whole machine.
2. **Write after.** When you learn a new fact (lead replied, call booked, number changed), update the right page and append one line to `log.md`.
3. **Link, don't copy.** Point to source files instead of pasting long content.
4. **Never store secrets.** No passwords, keys, tokens, seed phrases or full phone numbers.
5. **Date numbers.** Every metric gets a date and a source so staleness is visible.

## Raw inbox
When the owner sends something with "file this", save it into `raw/`, file it into the right page, log it, move it to `raw/done/`. Items marked "save for later" wait in `raw/` for the weekly pass.

## Weekly upkeep (fold into an existing weekly routine; don't add a new one)
- File everything left in `raw/`.
- Stale check: leads quiet for 10+ days with no reply, past-dated calls still marked upcoming, numbers older than ~30 days, broken links, orphan pages.
- Mark obvious ones (e.g. move to "parked"), log it, and report up to 5 with a suggested action (park / one bump / update). Never send anything on its own.

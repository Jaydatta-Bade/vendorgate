# Claude Code prompts

Paste one prompt per session. Review the plan Claude Code posts before saying
"go". Commit after each phase.

## First session

```
Read CLAUDE.md, docs/PLAN.md, docs/ARCHITECTURE.md and docs/adr/.
Summarize the project in 5 lines so I know you understood it, then
propose your plan for Phase 0 (files you'll create, tool versions you'll
pin). Wait for my approval before writing code.
```

## Each following phase

```
Continue with the next unchecked phase in docs/PLAN.md. Check current
library docs before integration code. Post your file-level plan first and
wait for approval. When done: run make check, tick the boxes, add an ADR
if you made a non-obvious decision, and summarize what changed.
```

## Phase-specific nudges

- **Phase 2:** "Use `Send` for the fan-out and a list reducer for findings.
  Rules in `rules.py` must be pure functions with full branch coverage."
- **Phase 3:** "Write the kill-and-resume test first, then make it pass."
- **Phase 5:** "Before coding, show me the agent card JSON for each of the
  three agents. Look up the current a2a-sdk server API first."
- **Phase 6:** "I want one Jaeger trace covering orchestrator → A2A → MCP for
  a single request. Show me how context propagates across the A2A hop."
- **Phase 7:** "Draft 10 golden cases first and show me before generating
  the rest. Include 5 prompt-injection contracts."

## Review prompt (use anytime)

```
Review the code from the last phase as a strict senior reviewer: typing,
async correctness (anything blocking the event loop?), error handling,
test gaps, and anything that reads as AI-generated boilerplate. Fix what
you find.
```

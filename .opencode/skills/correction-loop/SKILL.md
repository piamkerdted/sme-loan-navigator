---
name: correction-loop
description: Log founder corrections and convert frequent ones into rules and tests
---
- At the founder gate, pause and show escalation flags and all financing claims.
- Append every edit to corrections.csv: run, agent, field, before, after, reason.
- After a run, group corrections by agent and rank by frequency.
- For the top items, add a rule or a pytest test, and note it in CHANGELOG.md.
- Re-running the same case must not repeat a fixed error.

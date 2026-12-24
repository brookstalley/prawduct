---
paths:
  - "plugin/lib/backlog/**"
  - "plugin/skills/backlog/**"
---
# Learnings — backlog

- Advisory/audit data threaded through a success envelope must reach EVERY error return too — error paths use a different constructor (`core.from_transport_error`) that drops it, fatally for one-shot data. Grep error returns
- A precondition recorded only in PROSE is never re-evaluated — wire it as `blocked_by`, which `pick` re-checks every call. Tell: you are writing "GATED by X" into a body only a human will re-read

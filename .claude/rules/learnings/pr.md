---
paths:
  - "plugin/skills/pr/**"
  - "plugin/lib/pr_gate.py"
---
# Learnings — pr

- GitHub says CONFLICTING but a local trial merge is CLEAN: suspect a .gitattributes merge driver (e.g. merge=union) the server ignores — push the union resolution as a real sync commit. Tell: `git merge-tree --write-tree` exits 0, PR red

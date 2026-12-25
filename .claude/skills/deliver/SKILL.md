---
name: deliver
description: Takes a finished branch to a pull request ready for the owner. Use when the work on a branch is done, or when the user asks to deliver it.
---

1. `task check`.
2. At once: the `code-review` skill on the branch, and the `spec-reviewer` agent, given only the base.
3. Fix what they prove. Report what you dispute.
4. Open the pull request, or take it out of draft, and wait for CI.
5. Give the link, and what the owner must decide. Never merge.

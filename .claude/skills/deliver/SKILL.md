---
name: deliver
description: Takes a finished branch to a pull request the owner can review without opening the code. Runs the checks, has the code and the scenarios reviewed, opens or updates the pull request, then reads its review sheet. Use when the work on a branch is done, or when the user asks to deliver it or to open its pull request.
---

# From a finished branch to a review sheet

Step 4 of `CONTRIBUTING.md`. It never merges.

!`git status -sb 2>&1 | head -20 || true`
!`git log --oneline origin/main..HEAD 2>&1 | head -20 || true`

1. **Check.** Run `task check`. Red: fix it, or stop and say why you cannot.
2. **Review**, both at once: the `code-review` skill on the branch, and the `spec-reviewer` agent,
   told only the base of the branch.
3. **Fix** what they prove, then have the fixes reviewed. A finding you dispute is reported to the
   owner with your reason, never dropped.
4. **Open or update the pull request** with `.github/pull_request_template.md`, against the branch
   it starts from, and take it out of draft.
5. **Wait for CI, then read the review sheet** it posts. A new scenario "already true before" needs
   an explanation in the pull request, or a better scenario.
6. **Report** in a few lines: the link, what changes for the user, what is left for the owner to
   decide, and what was not verified.

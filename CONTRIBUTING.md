# How a change is made

1. **Spec**: the scenarios in [`specs/`](specs/), alone in a draft pull request. The owner approves
   them, then says go.
2. **Code**: until they pass. `task check` runs everything.
3. **Merge**: by the owner, who reads the diff of `specs/` and the color of CI, not the code.

A bug starts with the scenario that shows it. What the user cannot see starts at step 2.

## Try it

`task up` starts a new Home Assistant on <http://localhost:18123>, with Frigate, the simulated cameras
(account `fixture-user`, password `fixture-pass`) and the code of your working copy. `task down`
forgets it.

## Rules

- Write the least. No text repeats a test, a report, the code or another text.
- What matters is a scenario. What a tool can hold is a test in [`checks/`](checks/).
- A scenario is short, says what the user does and sees, and is never loosened to pass.
- A pull request says why in one sentence, then only what `specs/` and CI cannot: a choice to make.
  CI adds the screens it changes, before and after.
- Commits read `type(scope): effect`.

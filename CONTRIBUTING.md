# How a change is made

The owner reviews without opening the code. What they read instead is written in plain sentences,
and a machine plays those sentences on a real Home Assistant.

| To know | Read |
|---|---|
| Why the project exists | [`README.md`](README.md) |
| What it does | [`specs/`](specs/): every scenario is also a test |
| Why it is built this way | [`docs/decisions/`](docs/decisions/) |
| What a pull request changes | its review sheet, a comment CI keeps up to date |

## From a need to a merge

1. **Scenarios.** They come first, with a decision when the structure changes, in a draft pull
   request that holds nothing else. The owner approves them there.
2. **Go.** Approved scenarios do not start the work: the owner does.
3. **Code.** On the same branch, until the scenarios pass, and nothing more.
4. **Reviews.** `task check` is green, then the code and the scenarios are reviewed by someone who
   did not write them.
5. **Merge.** The owner alone, from the review sheet.

A bug starts with the scenario that shows it, and needs no approval when what is expected is not in
doubt. A change the user cannot see, such as a refactoring or an update, starts at step 3.

## Rules

A rule a tool can hold is a test, in [`checks/`](checks/). These need judgement:

- **What matters is in a scenario.** If losing it would bother the user, a scenario says it.
- **A scenario that passed before proves nothing.** A new one fails without the change. The review
  sheet says which.
- **A scenario is never loosened to pass.** Changing or removing one is a decision of the owner.
- **A change to a screen shows the screen**, before and after, at the width of a phone, in the pull
  request.
- **A piece of information has one home.** Elsewhere, link to it.
- **Commits and pull request titles** read `type(scope): subject`, in English, 72 characters at
  most, where the subject says the effect. Types: `feat`, `fix`, `refactor`, `test`, `docs`,
  `build`, `chore`.

[`.claude/rules/`](.claude/rules/) adds what holds for the [scenarios](.claude/rules/specs.md) and
for the [integration](.claude/rules/integration.md).

## Commands

They need Docker and [Task](https://taskfile.dev). `task` lists them all.

| Command | What it does |
|---|---|
| `task check` | Everything a pull request must pass, in about a minute |
| `task lint` | The fast part: style and rules of the repository |
| `task bench` | Every scenario, on a new Home Assistant with Frigate and a simulated camera |
| `task up`, `task down` | Start the bench to look around on `http://localhost:18123`, then stop it |

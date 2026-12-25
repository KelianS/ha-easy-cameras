---
name: spec
description: Turns a need into scenarios the owner approves, before any code. Use when the user describes something new the product should do, wants an existing behaviour changed, or asks to specify, frame or prepare a step.
argument-hint: "<the need>"
---

# From a need to approved scenarios

Steps 1 and 2 of `CONTRIBUTING.md`. It ends with a question, never with code.

The need: $ARGUMENTS

1. **Look first.** Read `specs/`, `docs/decisions/`, and `BRIEF.md` when it is there. What Home
   Assistant or an existing integration already does is not to be written: check it in their code or
   on the bench, not from memory.
2. **Try what is uncertain.** When the need rests on something nobody has run, run it on the bench
   (`task up`) before promising it. Throw the trial away.
3. **Write the scenarios**, by `.claude/rules/specs.md`: the case that works, then each way it can
   fail. Add a decision in `docs/decisions/` only when the structure of the project changes.
4. **Show them** in the conversation, in full, with the questions that change what the user needs or
   sees, each with your recommendation. Say what you settled alone, and what you tried or did not.
5. **Once they are approved**, commit them alone on a new `type/subject` branch and open a draft pull
   request. Its bench is red, since nothing plays the new sentences yet: say so.
6. **Ask for the go**, and stop there.

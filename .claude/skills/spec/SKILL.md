---
name: spec
description: Turns a need into scenarios the owner approves, before any code. Use when the user describes something new the product should do, or asks to specify, frame or prepare a step.
argument-hint: "<the need>"
---

Need: $ARGUMENTS

1. Check what Home Assistant or an integration already does, in its code or on the bench (`task up`),
   not from memory. Try there whatever is uncertain.
2. Write the scenarios: what works, then what can fail.
3. Show them, with only the questions the owner must answer.
4. Approved: commit them alone and open a draft pull request.
5. Ask for the go, and stop.

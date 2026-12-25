---
paths:
  - "specs/**"
  - "bench/tests/**"
---

# Writing a scenario

- One file per goal of the user, with a line under its title that says what they get.
- The title says the outcome and is unique in its file: "A wrong password is refused".
- The sentences say what the user does and sees, never how it works. Reuse a sentence that exists
  before writing a new one.
- Beside the case that works, say what happens when it does not, and what the user can do then.
- A step does what its sentence says, and no less. If it cannot check it, the sentence does not
  claim it.
- A scenario starts from nothing and depends on no other. What it installs is removed after it.
- A simulated camera answers what a real one was recorded answering. What is made up says so.

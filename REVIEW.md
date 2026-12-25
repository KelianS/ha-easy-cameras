# Reviewing the code

Report what can go wrong for someone using the product, with the path that leads there. What
`task check` holds (style, translations, private values) is not a finding.

Always important:

- a breach of [`.claude/rules/integration.md`](.claude/rules/integration.md);
- a password, or an address that carries one, in a log, an error or a test;
- a test or a check loosened, skipped or removed;
- code nothing uses, or an abstraction with a single use.

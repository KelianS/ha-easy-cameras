# 1. A specification is a test

## Problem

The owner wants to review without reading code, and to lose nothing that already works. A document
that describes the product cannot promise that: nothing fails when it stops being true.

## Decision

What the product does is written as scenarios in `specs/`, in Gherkin: plain sentences starting with
Given, When and Then. Each one is played on a real Home Assistant, with a real Frigate and a camera
that replays recorded answers. There is no other description of the product's behaviour.

On every pull request, CI plays the scenarios twice, on the product with the change and without it.
The review sheet it posts says what is new, changed or removed, and whether a new scenario really
depends on the change.

## What it costs

- A sentence can promise more than the code behind it checks. A tool cannot see that, so a reviewer
  who did not write it compares the two.
- Playing everything takes about a minute, and will take longer. What needs no Home Assistant is
  tested apart, in seconds.

## Rejected

- **Documents next to the tests, tied by identifiers.** Everything is written twice, and a tool can
  check that they cite each other, not that they agree.
- **Tests with descriptive names only.** A name has no room for the steps, and reading them means
  opening the code.

---
name: review-loop
description: One independent review by a fresh Sonnet 5.6. Triggers - "review loop", "fresh eyes", "get it reviewed", "soul loop", "duo", "council", "verify the PR", "verdict", land.py says nobody has reviewed it.
---

# Review

For what a machine can't answer: core files, a changed existing test, code no planted bug can reach, or when Jah asks. The gate decides which, so don't add reviews it didn't ask for.

1. One fresh Claude Sonnet 5.6 that did not build it, medium effort. No Codex or Astra (Jah 2026-12-30). Read-only on the product, free to run anything in a scratch copy.
2. Give it the request in Jah's words, the exact commit and its base, and what must hold. Not your reasoning, not your verdict, not other reviews.
3. Ask it to break the change by running it. Each problem needs an input, the wrong result, the right one, and a failing test left behind. An opinion is not a problem, and neither is a case no ordinary user or agent would meet, unless it loses data or money.
4. It ends with PASS or FAIL and `- ` lines naming what it ran and saw. "The builder's tests pass" is not evidence.
5. Reproduce each problem before you fix it, and reject what you can't. Its failing tests join the suite.
6. One round. A second only for a FAIL that reproduced, on the new commit. Still failing after that: start over from the request on a clean branch.

Record it with `land.py verdict REPO BRANCH PASS --builder WHO --reviewer WHO --evidence FILE`. A new commit needs a new verdict. Never write the evidence yourself.

A problem found here is a hole in the gate. Close it with a check.

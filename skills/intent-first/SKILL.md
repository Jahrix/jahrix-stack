---
name: intent-first
description: Own an engineering outcome from ordinary language through verified delivery. Use for defects, new behavior, user-visible or architectural changes, repeat failures, and interrupted implementation. Skip discussion, plan-only requests and trivial edits.
---

# Intent-first

One agent owns the change from the rough request to the trunk: it finds the cause, builds, tests, looks at the result and lands it. A second agent joins only when the landing gate asks for a review.

1. **Goal.** Say in one line how you read the request and which check will show it is done, including what must stay as it was. For what matters in each product see `project-goals`.
2. **Evidence before the edit.** Reproduce a fault, or measure what should get better, on the exact commit you start from. When two causes fit, run the cheapest experiment that tells them apart: switch one thing off, bisect, replay a recording. A plausible story is not a cause.
3. **Build** on a branch, in your own worktree if anyone else uses the checkout. The smallest change that removes the cause. A fixed fault leaves a test that failed before.
4. **Check the way it is used.** Prefer what is fast and repeats exactly: a unit test, a replay, a synthetic client, a headless window. Look at every image you make. Then the real app, if that is allowed. Say which of these you did. A build that succeeds proves nothing about a release.
5. **Land** with `ship`.
6. **Same mistake twice?** Make it impossible in the code, or else catch it in a test, the gate or a guard. A rule in a text file comes last, and an old one goes when a check replaces it.

Interrupted? `git status`, the branch and HANDOFF.md say where it stands. Results from an earlier commit do not count for this one.

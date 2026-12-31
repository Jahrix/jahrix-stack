---
name: ship
description: Triggers - "ship it", "land it", "commit and push", "merge", "merge it", "ready to merge", "open a PR", "make a PR", "is it done", CI failed, checks failed, merge-gate blocked, "no reviewer verdict", conventional commit.
---

# Ship

Finished work goes to the trunk through one gate. The trunk's own `.agents/land.json` says what is tested, so a branch can't loosen its own checks.

    python "$HOME/.local/share/jahrix-stack/intent-first/tools/land.py" run REPO BRANCH --push

It replays the branch on the newest trunk, tests that exact commit in a clean copy, plants bugs in the new lines to see whether the tests notice, and pushes only that commit. One landing at a time per repository. Without `--push` it is a rehearsal.

Put new tests in a new file: a branch that edits an existing test waits for a review.

- **Landed:** say so with the commit. Delete the branch and its worktree if they are yours.
- **Sent back, a test failed or a planted bug got through:** fix the code or add the missing test, and run it again. Don't weaken the check.
- **Sent back, nobody has reviewed it:** use `review-loop`, one round, then `land.py verdict` with the reviewer's evidence.
- **The trunk has no gate yet:** write `.agents/land.json` from the checks the repository already has, prove that it stops a planted bug, have it reviewed, and land it with `--bootstrap`.

The pre-push guard refuses a gated trunk any other way.

## Commits
`type(scope): what now works`, under 70 characters, seen from the user. A body only when the reason isn't obvious. Look at `git status --short` and stage files by name.

## A pull request instead
Only where the repository's rules ask for one, somebody outside works on it, or Jah asks. Then: push the branch, `gh pr create` with the repository's template, and T3's `watch_pull_request` instead of waiting. Merging needs green checks on the head commit and a review of it, posted with `sh "$HOME/.agents/tools/pr-verdict.sh"`. Merge with a merge commit, never a squash.

## Hosted CI
It costs money in private repositories. Use it for what this computer can't answer: another system, a clean machine, a release candidate. Never to repeat what the gate just ran, and never as a first try: a red run that a local run would have shown is wasted. `tools/measure.py ci OWNER/REPO` shows what it costs.

A public release, a tag or a store page is Jah's. A landing is not a release, and neither is a green build.

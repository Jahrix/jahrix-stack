---
name: megacook
description: Triggers - "/megacook", "mega cook", "engineering swarm", "swarm my repos", "cook overnight across everything", portfolio-wide discovery and implementation across several repositories and providers.
---

# Megacook

Use this only when the user asks for a swarm or a portfolio run. For one repository use intent-first.

The run is done when every ranked item is verified, handed off, or held with a stated reason, and the next session can continue from the handoff alone.

## Before spending anything

- Read the project and user rules. A request for this skill covers the workers it needs, up to three at a time including native swarm workers. When the user asks for as many as the machine carries, put `"workers": "adaptive"` in the queue: then only the measured memory, processor, graphics, disk and quota set the number. Sample again before each new worker, and start none while a resource is short. It does not cover publishing, merging, deleting, paid usage or launching apps.
- Read each provider's live quota, every window of it. The lowest window is the real limit. A meter belongs to one account, so confirm which account you are looking at. Unknown means unavailable: ask for a reading or use another route, and never move to API billing or another account.
- Check who already owns each repository: running threads, dirty worktrees, handoffs and reservations. Work around them.
- Write HANDOFF.md now, then replace it whenever the state changes.

## Discover

Script paths below are relative to this skill's folder.

`python scripts/inventory.py roots.json --workers 2` reads branches, dirt and handoffs from `roots.json` (`{"roots": ["path", ...]}`) and tags each checkout with its project identity. Exit 1 means some checkouts could not be read. List them apart and leave them alone, since a broken worktree link may hold the only copy of someone's work.

Split discovery by independent question or project family, not by equal file counts. Discovery is read-only. A finding needs a file and line or a log, the commit it was seen on, and a check that could prove it wrong. Drop findings already fixed on the main branch.

## Assign

Keep the queue as `{"jobs": [...], "active": [...]}` and run `python scripts/plan.py queue.json snapshot.json`. It merges duplicates, ranks by impact and confidence over cost and risk, and admits only work that fits the quota, memory, GPU and worker limits measured in the last ten minutes. Every held item carries its reason. Put custom provider routes in `~/.config/jahrix-stack/megacook-routes.json` mapping `discovery`, `implementation` and `review` to `{"provider", "account", "model"}` so reinstalls keep them; an invalid file stops with an error instead of falling back to defaults.

- `jobs`: `project`, `issue`, `role` (`discovery`, `implementation`, `review`), `evidence`, the scores `impact confidence cost risk` from 1 to 5, the needs `cpu ram vram disk` in cores and GB, and optional `slots` (1 to 3), `attempts`, `owner` and `blocked`. Implementation adds non-blank `checkout` and `isolated: true`. Review adds non-blank `candidate` and `builder`.
- `active`: the same fields for running work. Add `pending: true` until a new load sample includes it.
- `snapshot`: `observed`, `free`, `pressure` and `providers`. Every `observed` is Unix seconds.
  - `free` from T3's machine reading: `cpu` is cpuCount × (1 − cpuUsedPercent / 100), `ram` is memoryAvailableGb, `disk` is diskFreeGb. Leave out `vram` when unknown, and only jobs that need it wait.
  - Pass T3's `pressure` object unchanged. Elevated memory, GPU or I/O pressure halves the corresponding RAM, VRAM or disk budget. An unfamiliar elevated signal halves all budgets. Severe or unrecognized levels hold work.
  - Deduct pending jobs before admitting another worker. A pending job that exceeds the CPU, RAM or disk budget holds new work even when it requests zero of that resource. A VRAM shortage holds only GPU jobs.
  - `providers` is an object keyed by T3 provider id. Each has `account`, `model`, `subscription: true`, `paid_fallback: false`, `available: true`, `observed` and `remaining`, the percent left in every quota window, at least two. The id, account and model must match the routes table in `scripts/plan.py` or your routes file.

When a job moves from building to review, replace it instead of adding a second one.

Give a builder the goal, the reason, the evidence, the limits and a done-when check. It writes to its own worktree or a patch folder. When one provider runs out, hold only its jobs and keep the rest moving. If a worker is interrupted, resume its thread instead of starting a second one.

## Verify quickly

Make the check fast before running it often. In order: a unit or property test, a replay or fixture, a synthetic client, then the real runtime. Reproduce the failure on the old build first, then run the same check on the new one.

`python scripts/measure.py --label name --mode synthetic --state cold --candidate hash --log runs.jsonl --repeat 3 -- command` records timings and stops at a failure without averaging failed runs into the median. Batch files such as npm refuse arguments with shell characters. Compare equal labels, modes and warm or cold state. A synthetic pass never counts as a runtime pass.

- Name the exact commit or artifact hash each result belongs to. A rebuilt jar is a new candidate.
- Anything with a window can take the user's mouse. Run it headless or on a separate non-input desktop, and also disable cursor capture in the test build. Moving a window off-screen after launch is too late. If you cannot show that input is isolated, skip the run and say so.
- Reserve a heavy slot per machine resource, for one build or client at a time. Record the owner's process id. Clear a reservation only when it is yours and that process is gone.
- The builder never approves its own work. Give a fresh reviewer the exact candidate and the claims to break. Reproduce a serious finding before fixing it.
- After two failures with one cause, change the hypothesis. After three attempts, park the item.

## Hand off

Keep under 60 lines: verified results with hashes, work in progress with its location and thread, held items with reasons, failures, decisions only the user can make, and the next command. Keep account details, transcripts and private paths out of anything public.

At the end report what now works with before and after evidence, what was not tested, and the backlog. Feed a repeated failure back as a test or a script first, and as a line in this skill only when neither fits.

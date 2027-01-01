# Jahrixstack

How one person ships many projects with coding agents. It began as an adaptation of [Theo Browne's tstack](https://github.com/t3dotgg/tstack).

One capable agent owns a change from the rough request to the trunk. Three things steer it:

| | Where |
|---|---|
| **Design principles** | [design-principles](skills/design-principles/SKILL.md): only what agents got wrong without it |
| **Project goals** | [project-goals](skills/project-goals/SKILL.md): what "done" means in each product |
| **Empirical research** | [measure.py](tools/measure.py) for the workflow, [plant.py](tools/plant.py) for the tests: numbers instead of a skill that asks for them |

| Part | What it does |
|---|---|
| Landing | [land.py](tools/land.py) lands branches on the trunk without pull requests: one writer, the exact commit tested, and no green from a gate that ran nothing. It plants bugs in the new lines and asks for a reviewer only where they can't answer. Each repository keeps its gate in `.agents/land.json`. |
| Guards | [guards/git](guards/git) are Git hooks, so they hold for every agent and shell. A gated trunk moves only through a landing. [guards/shell](guards/shell) stops commands that reach somebody else's process or repository. |
| Skills | [intent-first](skills/intent-first/SKILL.md) to build, [ship](skills/ship/SKILL.md) to land, [review-loop](skills/review-loop/SKILL.md) when the gate asks for a review, [quality-loop](skills/quality-loop/SKILL.md) for what people see, [megacook](skills/megacook/SKILL.md) for many repositories at once and only on request. |
| Rough requests | [trial.py](tools/trial.py) gives a fresh agent a vague request in a throwaway repository and scores what its owner then has. [rough.py](tools/rough.py) holds the requests, each after a real one that went wrong. |
| Disk | [disk.py](tools/disk.py) removes old build output that Git ignores, twice a day at most, when a session starts. It never touches anything else. |
| Hosted CI | Only for what this computer can't answer: another system, a clean machine, outside contributors. |

## Order of defence

Make the mistake impossible in the code. If that fails, let a test, the gate or a guard catch it. Then a skill. Review finds what is missing, and each find becomes a check. This is [Lauren Tan's order](https://redreamality.com/blog/lauren-tan-poteto-trust-before-parallel/).

## Measured, December 2026

The month before this version, on one Windows computer:

- 235 agent sessions, 23,643 tool calls. `outcome.py`, a record of evidence that agents filled in themselves, was begun about 50 times and finished about 20. The landing gate now produces that evidence, so the record is gone.
- The three hooks at the end of every turn ran 1,220 times and stopped an agent twice. Gone.
- The guard against deleted tests read command text and stopped 71 commands. In 62 of them nothing that removes a file named a test. It now asks Git.
- Private repositories spent $20.76 of hosted CI at list price. macOS jobs that no longer exist were the largest part.
- A pull request in the largest repository took 208 minutes from opening to merge (median of 147).

Skills nobody used or that repeated another (`council`, `duo-loop`, `babysit-pr`, `file-pr`, `full-send`, `full-stop`, `leaving-pr-comments`, `modernize`, `takeover`) are in the history before this version.

Theo Browne's [idle GPU fault](https://www.ai.joaoqueiros.com/blog/t3-code-gpu-performance-bug-ai-debugging-fable-codex) is why step 2 of intent-first asks for an experiment: agents changed over 10,000 lines for a plausible cause before anyone switched the animations off. [DORA](https://dora.dev/capabilities/trunk-based-development/) describes the small branches this relies on.

## Use

Python 3.10+ and Git.

    python tools/install.py          skills, guards and tools for Claude and Codex; what it replaces goes to a backup
    python tools/land.py run REPO BRANCH --push
    python tools/measure.py ci OWNER/REPO
    python tests/run.py

The gate runs on this computer and runs the branch's own code. It is no sandbox and it can't see other systems.

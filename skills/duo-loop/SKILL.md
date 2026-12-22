---
name: duo-loop
description: Independent engineering review for authorized high-risk work or a requested review loop. Use two reviewers only when requested or required by policy.
---

# Independent review

Respect the host, repository and user restrictions on delegation. If unavailable, report the gap and run a counterexample yourself. Never substitute self-review for an independent gate.

Use one fresh read-only reviewer by default. For an explicit duo request use two if permitted. Honor named reviewers, counts and budget limits. Resolve available provider, reasoning support, data permissions and cost from the live host. Where trials exist compare like cases and versions with `tools/compare.py` in the stack root. Filter to available, authorized providers and supported effort levels. Prioritize verified outcomes and regressions, then fewer interventions, usage and time. Retain the current eligible choice when evidence is missing. Use greater effort for interacting invariants or uncertainty only when supported. No unasked fallback.

Give each reviewer only the original outcome, constraints, acceptance, exact base and candidate, including new files. Use `intent-first`'s `brief` when available. No parent history, builder rationale, proposed verdict or other reviews. In T3 use its authorized native or delegate route, in Codex a context-free agent, in Claude an isolated read-only reviewer. If isolation is unavailable, say so. Keep a distinct review run reference. Never send private diffs to an unapproved provider.

Ask for a concrete failing case, affected code, expected versus actual behavior, severity and coverage gaps. Obtain first verdicts independently. Test disputed claims locally against the same candidate. A reproducible defect outweighs a vote. Resolve contradictions or retain an explicit blocker. Apply justified changes in one batch. Recheck affected behavior and obtain fresh review for a changed candidate when required. Limit routine follow-up to one focused round. Escalate unresolved material risk without looping or weakening the merge gate.

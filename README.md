# Jahrixstack

An adaptation of [Theo Browne’s tstack](https://github.com/t3dotgg/tstack). The [intent-first skill](skills/intent-first/SKILL.md) owns an ordinary engineering outcome. Small edits stay inline. The existing PR skills retain their distinct publication and merge boundaries.

| Decision | Existing behavior retained or corrected |
|---|---|
| Scope | Reuse project instructions and focused checks. Time alone never warrants approval. Expensive or consequential actions retain their gates. |
| Verification | Bind evidence to HEAD, index and dirty file contents. Screenshots require actual inspection. An interruption invalidates a check in progress. |
| Review | [duo-loop](skills/duo-loop/SKILL.md) defines one fresh review protocol. Council requests wider coverage explicitly. Provider and effort depend on allowed capabilities and comparable results. No agent launch by these scripts. |
| Portfolio runs | [megacook](skills/megacook/SKILL.md) covers discovery and implementation across many repositories and providers, only on request. Its scripts read Git state, plan admission from supplied quota and load readings, and time checks. They launch no agents. |
| Delivery | Full-send and full-stop retain separate merge authority. File-pr, takeover, modernize and leaving-pr-comments retain their existing roles. Babysit-pr uses T3’s native watch or the existing standalone watcher. |
| Landing | [land.py](tools/land.py) lands branches on the trunk without pull requests: one writer, the exact commit tested, no green from a gate that ran nothing. [plant.py](tools/plant.py) puts bugs into the new lines, and a branch whose tests catch them all needs no reviewer. Core files, changed tests and code no planted bug can reach do. Each repository keeps its gate in `.agents/land.json`. It runs on this computer only, so other systems are checked by CI after the landing. |
| Recovery | Local SQLite state under the user profile. Handoffs verify a shared revision and file contents and carry no pass or permission. Session and usage-limit recovery remain host features. |

## Evidence behind the changes

- [Theo’s review loop](https://github.com/t3dotgg/tstack/blob/main/skills/sol-loop/SKILL.md) and [Lauren Tan’s pstack](https://github.com/cursor/plugins/tree/main/pstack/skills/correct) informed fresh criticism and moving repeated failures into executable checks. Automatic panels conflict with the installed helper policy.
- Julius Marminge’s [#62590](https://github.com/pingdotgg/t3code/pull/62590) reproduced excess reads with synthetic historical data. [#62603](https://github.com/pingdotgg/t3code/pull/62603) distinguished progress from findings on edited comments. [Theo’s follow-up](https://github.com/pingdotgg/t3code/pull/62961) and [#62405](https://github.com/pingdotgg/t3code/pull/62405) informed bounded reads and cache invalidation.
- Maria’s [schedule gates](https://github.com/pingdotgg/t3code/pull/50365), [remote questions](https://github.com/pingdotgg/t3code/pull/59564), [context boundaries](https://github.com/pingdotgg/t3code/pull/61154) and [MCP liveness](https://github.com/pingdotgg/t3code/pull/59617) informed checking current state, suppressing stale wakes and using native remote transport. No duplicate scheduler or MCP server.
- [Boris Cherny](https://github.com/anthropics/claude-code/pull/16549), [Peter Steinberger](https://steipete.me/posts/just-talk-to-it), [Mitchell Hashimoto](https://mitchellh.com/writing/my-ai-adoption-journey) and [Simon Willison](https://simonwillison.net/guides/agentic-engineering-patterns/red-green-tdd/) informed scoped tools, short verification cycles, recurring corrections and failing-first fixtures.
- [OpenAI’s harness](https://openai.com/index/harness-engineering/), [Anthropic’s evaluation guidance](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) and [harness audit](https://claude.dev/blog/unhobbling-agent-harnesses/) motivate direct output checks and removing rituals that no longer improve outcomes. [Claude goals](https://code.claude.com/docs/en/goal) and [Codex hooks](https://developers.openai.com/codex/hooks/) have distinct pause, trust and continuation semantics.

## Verification and model trials

Python 3.10+, Git. Run `python3 -m unittest discover -s tests` and `python3 -m unittest discover -s skills/babysit-pr/tests`. Set `JAH_VISUAL_TEST=1` with Node, Playwright and its Chromium headless shell installed to include actual rendering. The static renderer disables page scripts and network loads. Use native project tests and screenshots for dynamic apps.

`tools/bench.py start CASE PROVIDER MODEL EFFORT` makes a disposable task (runtime, seats or watch). Give a permitted model only the work directory and its request. `score RUN --interventions N --tests RUN/work/test.py --evidence FILE` runs held-out behavior checks and the candidate regression against the original and result. Optional measured `--tokens` and `--tool-calls` stay unknown when absent. Use an isolated, authorized test environment and inspect candidate code before scoring. This executes Python, without a security sandbox. Evidence presence is measured separately from its quality. `tools/compare.py` groups score files by case, scorer version, provider, model and effort. Keep runtime environment and budgets fixed. Never promote a model on synthetic fixture runs alone.

The scripts do not edit trust, install providers, submit prompts or start sessions. Hooks are optional. Check effective registration with the host. Codex must trust each new definition before it runs. File checks alone cannot establish host execution.

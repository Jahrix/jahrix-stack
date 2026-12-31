#!/bin/sh
# PreToolUse hook (Bash): `gh pr merge` needs green CI and a PASS verdict from a fresh reviewer for the PR's current head commit
# (skill verify-pr posts it with ~/.agents/tools/pr-verdict.sh). A new push voids the verdict. Idea: Lauren Tan's "an owner
# can't authorise its own merge". JAH_OK=1 overrides when Jah asked for this merge without review.
IN=$(cat)
cmd=$(printf '%s' "$IN" | jq -r '.tool_input.command // empty' 2>/dev/null)
# only a line that runs it (line start, or after && ; | or env assignments), not text that mentions it
printf '%s' "$cmd" | grep -qE '(^|&&|;|\|)[[:space:]]*([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*[[:space:]]+)*gh[[:space:]]+pr[[:space:]]+merge([[:space:]]|$)' || exit 0
case "$cmd" in *JAH_OK=1*) exit 0 ;; esac
deny() { jq -n --arg r "$1" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'; exit 0; }
args=$(printf '%s' "$cmd" | sed -nE 's/.*gh[[:space:]]+pr[[:space:]]+merge(.*)/\1/p' | sed -E 's/[;&|].*//')
pr=$(printf '%s' "$args" | grep -oE '(^|[[:space:]])([0-9]+|https://github.com/[^[:space:]]+/pull/[0-9]+)([[:space:]]|$)' | head -1 | tr -d ' ')
repo=$(printf '%s' "$args" | sed -nE 's/.*(-R|--repo)[[:space:]=]+([^[:space:]]+).*/\2/p')
dir=$(printf '%s' "$cmd" | sed -nE 's/^[[:space:]]*cd[[:space:]]+"([^"]+)".*/\1/p;s/^[[:space:]]*cd[[:space:]]+([^"[:space:]&;]+).*/\1/p' | head -1)
[ -n "$dir" ] || dir=$(printf '%s' "$IN" | jq -r '.cwd // empty' 2>/dev/null)
cd "${dir:-.}" 2>/dev/null || true
# stdout only: gh prints hints on stderr (2.105: "gh event listen"), which would break the JSON.
err=$(mktemp); json=$(gh pr view $pr ${repo:+-R "$repo"} --json number,headRefOid,comments,statusCheckRollup 2>"$err") || { e=$(cat "$err"); rm -f "$err"; deny "merge-gate: couldn't read the PR ($e). Name it: gh pr merge <number> -R owner/repo."; }
rm -f "$err"
head=$(printf '%s' "$json" | jq -r .headRefOid)
num=$(printf '%s' "$json" | jq -r .number)
bad=$(printf '%s' "$json" | jq -r '[.statusCheckRollup[]? | select((.conclusion // .state // "") as $c | ($c|ascii_upcase) as $u | $u != "SUCCESS" and $u != "NEUTRAL" and $u != "SKIPPED")] | map(.name // .context) | join(", ")')
[ -z "$bad" ] || deny "merge-gate: PR #$num has checks that are not green yet: $bad. Wait (gh pr checks $num --watch) or fix them first."
verdict=$(printf '%s' "$json" | jq -r '[.comments[] | select(.body | test("^<!-- pr-verdict -->"))] | last | .body // ""')
[ -n "$verdict" ] || deny "merge-gate: PR #$num has no reviewer verdict. Run skill verify-pr: a fresh reviewer (not you, the builder) checks the change against the original request and posts a verdict with ~/.agents/tools/pr-verdict.sh."
printf '%s' "$verdict" | grep -q "^Verdict: PASS for $head" || deny "merge-gate: PR #$num's last verdict is not a PASS for the current head ${head%"${head#???????}"}. A push after review voids the verdict, and a FAIL blocks. Run skill verify-pr again on this commit."
printf '%s' "$verdict" | sed -n '/^Evidence:/,$p' | grep -qE '^- .{12,}' || deny "merge-gate: PR #$num's verdict has no evidence lines. The reviewer must name what it checked itself (test run, screenshot looked at), not 'the builder said tests pass'."
exit 0

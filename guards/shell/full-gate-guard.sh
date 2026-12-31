#!/bin/sh
# PreToolUse hook (Bash): allows one full Gradle gate (GRADLE_FULL=1) per repo per hour. A second one inside the hour is refused:
# agents were bypassing quiet-gradle with GRADLE_FULL=1 on every step (51 full runs on 2026-10-25..27). JAH_OK=1 overrides when Jah asked.
IN=$(cat)
cmd=$(printf '%s' "$IN" | jq -r '.tool_input.command // empty' 2>/dev/null)
case "$cmd" in *GRADLE_FULL=1*gradlew*|*gradlew*GRADLE_FULL=1*) ;; *) exit 0 ;; esac
case "$cmd" in *JAH_OK=1*) exit 0 ;; esac
dir=$(printf '%s' "$cmd" | sed -nE 's/^[[:space:]]*cd[[:space:]]+"([^"]+)".*/\1/p;s/^[[:space:]]*cd[[:space:]]+([^"[:space:]&;]+).*/\1/p' | head -1)
[ -n "$dir" ] || dir=$(printf '%s' "$IN" | jq -r '.cwd // empty' 2>/dev/null)
[ -n "$dir" ] || dir=$PWD
dir=$(eval echo "$dir" 2>/dev/null)
ROOT=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || ROOT=$dir
STATE=/tmp/agents-full-gate
mkdir -p "$STATE"
KEY=$(printf '%s' "$ROOT" | shasum | cut -c1-16)
now=$(date +%s)
last=$(cat "$STATE/$KEY" 2>/dev/null || echo 0)
if [ $((now - last)) -lt 3600 ]; then
	at=$(date -r "$last" +%H:%M)
	jq -n --arg r "A full gate already ran in $ROOT at $at. Full gates run once before a merge or at the end of a phase. Run the affected tests instead: plain ./gradlew test (the quiet-gradle hook narrows it and reruns last failures). If Jah asked for another full run, put JAH_OK=1 in the command." \
		'{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
	exit 0
fi
echo "$now" > "$STATE/$KEY"
exit 0

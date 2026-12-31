#!/bin/sh
# PreToolUse hook (Bash): wraps plain `gradlew build|test|check|runGametest` commands so only failures and skipped tests reach the agent.
# Anything that is not a simple chain of cd / gradlew commands is left alone. Put GRADLE_FULL=1 in the command for the full output.
cmd=$(jq -r '.tool_input.command // empty' 2>/dev/null)
[ -z "$cmd" ] && exit 0
case "$cmd" in *GRADLE_FULL=1*|*gradle-quiet-run*) exit 0 ;; esac
# game tests run ~900 tests: a redirected or piped runGametest would slip past the narrowing below, so it is refused
if printf '%s' "$cmd" | grep -qE 'gradlew[^|;&]*\brun[Gg]ame[Tt]est\b' && printf '%s' "$cmd" | grep -qE '[|;<>`]|\$\(|(^|[^&])&([^&]|$)'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"runGametest with a redirect, pipe or ; skips the test narrowing and runs every game test. Run it plain (cd <dir> && ./gradlew runGametest --offline): the hook narrows it to the affected tests, takes the shared game-test lock and filters the output. For the full gate once at the end of a phase, put GRADLE_FULL=1 in the command."}}'
  exit 0
fi
# a piped or redirected test task (test, ataTest, any *Test) skips the narrowing below and runs the whole suite (Jah
# 2026-11-12: a 20-minute :fabric:ataTest | tail): refused unless it names its own --tests
if printf '%s' "$cmd" | sed -E 's/-x +[^ ]+//g' | grep -qE 'gradlew[^|;&]*[A-Za-z:]*([^A-Za-z]t|T)est\b' && ! printf '%s' "$cmd" | grep -q -- '--tests' \
  && printf '%s' "$cmd" | grep -qE '[|;<>`]|\$\(|(^|[^&])&([^&]|$)'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"A Gradle test task with a pipe, redirect or ; runs the whole suite. Name the classes with --tests, or run it plain so the hook narrows it. Jah wants tests at the end (CI on the PR), not mid-task."}}'
  exit 0
fi
# no pipes, redirects, substitutions, semicolons or background jobs: only `cd ... && ./gradlew ... && ./gradlew ...`
printf '%s' "$cmd" | grep -qE '[|;<>`]|\$\(|(^|[^&])&([^&]|$)' && exit 0
printf '%s' "$cmd" | grep -qE '(^|&& *)(\./)?gradlew +[^&]*\b(test|build|check|runGametest|runGameTest)\b' || exit 0
printf '%s' "$cmd" | tr '&' '\n' | grep -v '^$' | sed 's/^ *//' | grep -qvE '^(cd +[^ ]|cd +"[^"]*" *$|(\./)?gradlew )' && exit 0
jq -n --arg c "bash ~/.agents/hooks/gradle-quiet-run.sh <<'GRADLE_QUIET_EOF'
$cmd
GRADLE_QUIET_EOF" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"allow",permissionDecisionReason:"Gradle output filtered to failures and skipped tests",updatedInput:{command:$c}}}'

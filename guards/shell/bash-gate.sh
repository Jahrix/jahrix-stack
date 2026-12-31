#!/bin/sh
# PreToolUse hook (Bash and PowerShell): the only entry in settings.json for the Bash guards below. Starting them all costs about 1.7 s per
# command on Windows, so this reads the call once with shell builtins and starts only the guards the command could trigger.
# Each pattern is broader than what its guard looks for: a miss here means the guard would have let the command through.
# When you change a guard, or add one, update its pattern here and run tests/bash-gate.test.sh.
IFS= read -r -d '' IN 2>/dev/null
[ -n "$IN" ] || IN=$(cat)
run=
case $IN in *merge*) run="$run merge-gate" ;; esac
case $IN in *[Kk][Ii][Ll][Ll]*|*[Ss][Tt][Oo][Pp]-[Pp]*|*[Ss][Pp][Pp][Ss]*|*runClient*|*quickPlay*|*startmc*) run="$run busy-guard" ;; esac
case $IN in *GRADLE_FULL=1*) run="$run full-gate-guard" ;; esac
case $IN in *rerun-tasks*|*gh*issue*|*gh*pr*|*gh*api*) run="$run git-guard" ;; esac
case $IN in *gradlew*) run="$run quiet-gradle" ;; esac
# an empty call, or escaped characters the patterns cannot see through: run them all
case $IN in ''|*'\u00'*) run="merge-gate busy-guard full-gate-guard git-guard quiet-gradle" ;; esac
[ -n "$run" ] || exit 0

H=${0%/*}
T=$(mktemp -d) || { echo "bash-gate: no temp folder, so the guards could not run." >&2; exit 2; }
trap 'rm -rf "$T"' EXIT
for g in $run; do
	( printf '%s' "$IN" | sh "$H/$g.sh" >"$T/$g.out" 2>"$T/$g.err"; echo $? >"$T/$g.rc" ) &
done
wait
# a block (exit 2) wins, then a deny, then a rewrite of the command
for g in $run; do
	read -r rc <"$T/$g.rc"
	[ "$rc" = 2 ] && { cat "$T/$g.err" >&2; block=1; }
done
[ -z "$block" ] || exit 2
for g in $run; do grep -q '"permissionDecision": *"deny"' "$T/$g.out" && { cat "$T/$g.out"; exit 0; }; done
for g in $run; do [ -s "$T/$g.out" ] && { cat "$T/$g.out"; exit 0; }; done
exit 0

#!/bin/sh
# PreToolUse guard (Bash): enforces Jah's git rules. Exit 2 blocks the call and shows the message to the agent.
# What a commit or a push may hold is checked by guards/git, on the real files and refs.
# - no issues or PRs on repos that aren't Jah's (Jahrix, aurelia-works) unless JAH_OK=1 is in the command
# - no `--rerun-tasks` unless STALE_PROVEN=1 is in the command
cmd=$(jq -r '.tool_input.command // empty' 2>/dev/null)
[ -z "$cmd" ] && exit 0
# repo the command runs in: a leading `cd DIR` or `git -C DIR`, else the session's folder
dir=$(printf '%s' "$cmd" | sed -nE 's/^[[:space:]]*cd[[:space:]]+("([^"]+)"|([^[:space:]&;]+)).*/\2\3/p' | head -1)
[ -z "$dir" ] && dir=$(printf '%s' "$cmd" | sed -nE 's/.*git[[:space:]]+-C[[:space:]]+("([^"]+)"|([^[:space:]&;]+)).*/\2\3/p' | head -1)
dir=$(eval echo "$dir" 2>/dev/null)
[ -n "$dir" ] && [ -d "$dir" ] || dir=$PWD
if printf '%s' "$cmd" | grep -qE 'gradlew[^;&|]*[[:space:]][-][-]rerun-tasks' && ! printf '%s' "$cmd" | grep -q 'STALE_PROVEN=1'; then
  echo "Blocked: --rerun-tasks forces a full rebuild. Use it only when a stale build is proven; then put STALE_PROVEN=1 in the command." >&2
  exit 2
fi

if printf '%s' "$cmd" | grep -qE 'gh[[:space:]]+(issue|pr)[[:space:]]+(create|comment|review)' ||
  printf '%s' "$cmd" | grep -E 'gh[[:space:]]+api[^&;|]*/(issues|pulls)' |
  grep -qE '[[:space:]]([-]X|[-][-]method)[[:space:]=]*(POST|PUT|PATCH|DELETE)|[[:space:]]([-]f|[-]F|[-][-]field|[-][-]raw-field|[-][-]input)[[:space:]=]'; then
  printf '%s' "$cmd" | grep -q 'JAH_OK=1' && exit 0
  target=$(printf '%s' "$cmd" | sed -nE 's/.*(--repo|-R)[[:space:]=]+([^[:space:]]+).*/\2/p' | head -1)
  [ -z "$target" ] && target=$(printf '%s' "$cmd" | sed -nE 's#.*gh[[:space:]]+api[^&;|]*repos/([^/[:space:]]+/[^/[:space:]]+)/.*#\1#p' | head -1)
  [ -z "$target" ] && target=$(git -C "$dir" remote get-url origin 2>/dev/null)
  if ! printf '%s' "$target" | grep -qiE '(^|[/:])(Jahrix|aurelia-works)/'; then
    echo "Blocked: '$target' isn't Jah's repo (Jahrix or aurelia-works). Write owner/name out if it stands in a variable. Never post issues, PRs or comments upstream unless Jah asked; if Jah did, put JAH_OK=1 in the command." >&2
    exit 2
  fi
fi
exit 0

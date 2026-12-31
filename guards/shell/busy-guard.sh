#!/bin/sh
# PreToolUse guard: stops agents from launching a second Minecraft client or killing apps someone is using.
# Exit 2 blocks the call and shows the message to the agent.
cmd=$(jq -r '.tool_input.command // empty' 2>/dev/null)
[ -z "$cmd" ] && exit 0
if printf '%s' "$cmd" | grep -qE 'runClient|quickPlay|startmc'; then
  if pgrep -f 'KnotClient|net.minecraft.client.main' >/dev/null 2>&1; then
    echo "Blocked: a Minecraft client is already running (Jah or another agent is using it). Ask Jah before launching another." >&2
    exit 2
  fi
fi
# any kill by name, path or port match (pkill, killall, pgrep/lsof/pidof piped or substituted into kill); JAH_OK=1 when Jah asked
case "$cmd" in *JAH_OK=1*) exit 0 ;; esac
# where a command starts: a line, after ; | & ( { or a quote handed to -c, or behind xargs, sudo, then, do. A text that names one is no command.
at='(^|[;|&({`]|[[:space:]]-c[[:space:]]+["'"'"']|(^|[[:space:]])(xargs|sudo|then|do|else)[[:space:]])[[:space:]]*([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*[[:space:]]+)*([^[:space:]"]*[/\\])?'
if printf '%s' "$cmd" | grep -qE "$at"'(pkill|killall)([[:space:]]|$)|(pgrep|lsof|pidof)[^;&]*\|[[:space:]]*xargs[[:space:]]+(-[^[:space:]]+[[:space:]]+)*kill\b|kill[^;&|]*(\$\(|`)[[:space:]]*(pgrep|lsof|pidof|ps)\b' ||
  printf '%s' "$cmd" | grep -qiE "$at"'(taskkill(\.exe)?[^;&|]*[[:space:]]//?im\b|(stop-process|spps)[^;&|]*[[:space:]]-(name|n)\b|(get-process|gps)[^;&]*\|[^;&]*(stop-process|spps|kill)\b)'; then
  echo "Blocked: killing by name, path or port match can hit Minecraft, studio servers or another agent's processes. Find the PID (pgrep -fl, lsof -i :PORT), check it with ps -p PID -o pid,command, and kill only a PID you started or Jah named: kill PID. If Jah asked for this exact kill, put JAH_OK=1 in the command." >&2
  exit 2
fi
exit 0

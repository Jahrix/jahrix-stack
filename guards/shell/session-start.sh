#!/bin/sh
# SessionStart: clears old build output, then shows the repo's handoff and git state once, so agents don't go looking for it.
DISK="$HOME/.local/share/jahrix-stack/intent-first/tools/disk.py"
if [ -f "$DISK" ] && command -v python >/dev/null 2>&1; then
  ( python "$DISK" --auto </dev/null >/dev/null 2>&1 ) &
fi
git rev-parse --show-toplevel >/dev/null 2>&1 || exit 0
root=$(git rev-parse --show-toplevel)
if [ -f "$root/HANDOFF.md" ]; then
  echo "== HANDOFF.md (first 30 lines)"
  head -30 "$root/HANDOFF.md"
fi
echo "== git: branch $(git branch --show-current), $(git status --short | wc -l | tr -d ' ') uncommitted files, $(git worktree list | wc -l | tr -d ' ') worktrees"
exit 0

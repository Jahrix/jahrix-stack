#!/bin/sh
# Shared gate for Jah's global git hooks.
# Only police repos that are Jah's, or that opt in with AGENTS.md, CLAUDE.md or .agents/.
# Set SKIP_HOOKS=1 in the environment to bypass a hook for one command.

[ "${SKIP_HOOKS:-0}" = "1" ] && exit 0

repo_root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
url=$(git config --get remote.origin.url 2>/dev/null || true)

case "$url" in
	*Jahrix/*|*aurelia-works/*) exit 0 ;;
esac

[ -f "$repo_root/AGENTS.md" ] || [ -f "$repo_root/CLAUDE.md" ] || [ -d "$repo_root/.agents" ] || exit 0

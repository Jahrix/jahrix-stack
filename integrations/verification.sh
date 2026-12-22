# Replacement for the old TREE assignment only. Keep the installed guard and thresholds.
TREE=$(cd "$ROOT" && python3 -I "$HOME/.agents/skills/intent-first/scripts/outcome.py" fingerprint 2>/dev/null) || TREE=
# A fingerprint failure cannot authorize a cached pass.
if [ -z "$TREE" ]; then
    echo "verify-stop: no reliable cache key, running the check uncached" >&2
    TREE="uncached-$$"
fi

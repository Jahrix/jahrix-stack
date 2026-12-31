#!/bin/bash
# Runs the Gradle command on stdin, then prints only what matters: the build result, errors, and the failed and skipped tests.
cmd=$(cat)
dir=$(printf '%s' "$cmd" | sed -nE 's/^[[:space:]]*cd[[:space:]]+("([^"]+)"|([^[:space:]&;]+)).*/\2\3/p' | head -1)
[ -n "$dir" ] && [ -d "$dir" ] || dir=$PWD
mark=$(mktemp); log=$(mktemp)
scoped=$(printf '%s' "$cmd" | python3 ~/.agents/hooks/gradle-scope.py "$dir")
note=$(printf '%s\n' "$scoped" | head -1)
run=$(printf '%s\n' "$scoped" | tail -n +2)
[ -n "$note" ] && echo "[scope] $note"
# game tests from several agents at once starve each other (timeouts): one at a time, a dead holder's lock is taken over
lock=/tmp/ata-gametest.lock
if printf '%s' "$run" | grep -qE '\brun[Gg]ame[Tt]est\b'; then
  until mkdir "$lock" 2>/dev/null; do
    holder=$(cat "$lock/pid" 2>/dev/null)
    if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then rm -rf "$lock"; continue; fi
    sleep 15
  done
  echo $$ > "$lock/pid"
  trap 'rm -rf "$lock"' EXIT
fi
bash -c "$run" >"$log" 2>&1
rc=$?
# the lines that explain a failed build (loot-table and server log noise stays out)
awk '
  /^> Task .* FAILED/ || /^FAILURE:/ || /^BUILD (SUCCESSFUL|FAILED)/ || /error: / || /required tests failed/ || /gametest\.[A-Za-z0-9_]+ failed!/ || /^ +- aurelia_transit_architecture_gametest/ { print; next }
  /What went wrong:/ { print; keep = 4; next }
  keep > 0 { print; keep--; next }
' "$log" | awk '!seen[$0]++' | head -60
gitdir=$(git -C "$dir" rev-parse --absolute-git-dir 2>/dev/null)
python3 - "$dir" "$mark" "$gitdir" "$note" <<'PY'
import sys, glob, os
import xml.etree.ElementTree as ET
root, mark, gitdir, note = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
since = os.path.getmtime(mark)
tests = failed = skipped = 0
bad, ign = [], []
ran, failed_now = set(), set()
for f in glob.glob(os.path.join(root, "build", "test-results", "**", "TEST-*.xml"), recursive=True):
    if os.path.getmtime(f) < since - 2:
        continue
    for case in ET.parse(f).getroot().iter("testcase"):
        tests += 1
        ran.add(case.get("classname", ""))
        name = f'{case.get("classname", "").split(".")[-1]}.{case.get("name")}'
        for tag in ("failure", "error"):
            node = case.find(tag)
            if node is not None:
                failed += 1
                failed_now.add(case.get("classname", ""))
                bad.append(f'FAILED  {name}: {(node.get("message") or "").splitlines()[0][:240] if node.get("message") else ""}')
        if case.find("skipped") is not None:
            skipped += 1
            failed_now.add(case.get("classname", ""))
            ign.append(f"SKIPPED {name}")
if tests and gitdir:
    ff = os.path.join(gitdir, "ata-quiet-failed")
    prev = set(open(ff).read().split()) if os.path.exists(ff) else set()
    open(ff, "w").write("\n".join(sorted((prev - ran) | failed_now)))
    # the marker moves only when the hook chose the tests: a run that named its own --tests has not covered the changes
    if "scoped to" in note:
        mk = os.path.join(gitdir, "ata-quiet-marker")
        open(mk, "a").close()
        os.utime(mk, (os.path.getmtime(mark),) * 2)
if tests:
    print(f"tests: {tests}, failed: {failed}, skipped: {skipped}")
    for line in bad[:40] + ign[:40]:
        print(line)
PY
rm -f "$mark" "$log"
exit $rc

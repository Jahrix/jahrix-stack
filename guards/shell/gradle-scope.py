#!/usr/bin/env python3
"""Narrows a broad gradlew test/build/check command to the tests that matter.

stdin: the command; argv[1]: the repo directory. stdout: line 1 a note, then the command to run.
Scope = test classes of the files changed since the last scoped run (mtime newer than the marker kept in the git dir) plus the
classes that failed or were skipped last time. The game tests (runGametest) run only when blocks, assets or game tests changed.
A command that already says --tests, or has no git repository, is passed through unchanged.
"""
import os, re, subprocess, sys

cmd = sys.stdin.read().strip()
root = sys.argv[1]


def git(*args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True).stdout.strip()


gitdir = git("rev-parse", "--absolute-git-dir")
top = git("rev-parse", "--show-toplevel")
if not gitdir or not top:
    print(""); print(cmd); sys.exit(0)
marker = os.path.join(gitdir, "ata-quiet-marker")
failed_file = os.path.join(gitdir, "ata-quiet-failed")
since = os.path.getmtime(marker) if os.path.exists(marker) else None

changed = []
for line in git("status", "--porcelain", "--untracked-files=all").splitlines():
    path = line[3:].split(" -> ")[-1].strip('"')
    full = os.path.join(top, path)
    if os.path.isfile(full) and (since is None or os.path.getmtime(full) > since):
        changed.append(path)

tests_dir = os.path.join(top, "src", "test", "java")
test_files = []
for dp, _, fs in os.walk(tests_dir):
    for f in fs:
        if f.endswith(".java"):
            test_files.append(os.path.join(dp, f))
sources = {t: open(t, encoding="utf-8", errors="ignore").read() for t in test_files}


def fqcn(test_path):
    rel = os.path.relpath(test_path, tests_dir)[:-5]
    return rel.replace(os.sep, ".")


classes = set()
gametest = False
for path in changed:
    if path.startswith("src/test/java/") and path.endswith("Test.java"):
        classes.add(fqcn(os.path.join(top, path)))
    elif path.startswith("src/main/java/") and path.endswith(".java"):
        name = os.path.basename(path)[:-5]
        word = re.compile(r"\b" + re.escape(name) + r"\b")
        for t, text in sources.items():
            if t.endswith("Test.java") and (os.path.basename(t) == name + "Test.java" or word.search(text)):
                classes.add(fqcn(t))
        if "/registry/" in path:
            gametest = True
    elif path.startswith("src/gametest/") or re.match(r"src/main/resources/(assets/[^/]+/(blockstates|models)|data)/", path):
        gametest = True
    elif path.startswith("src/main/resources/studio/"):
        for t in test_files:
            if "/studio/" in t and t.endswith("Test.java"):
                classes.add(fqcn(t))
if os.path.exists(failed_file):
    classes.update(c for c in open(failed_file).read().split() if c)

segments = [s.strip() for s in cmd.split("&&")]
out, notes = [], []
for seg in segments:
    if "gradlew" not in seg or "--tests" in seg:
        out.append(seg); continue
    toks = seg.split()
    broad = [t for t in toks if t in ("test", "build", "check")]
    game = [t for t in toks if t in ("runGametest", "runGameTest")]
    if not broad and not game:
        out.append(seg); continue
    rest = [t for t in toks if t not in ("test", "build", "check", "runGametest", "runGameTest")]
    if broad:
        if classes:
            args = " ".join("--tests " + c for c in sorted(classes))
            out.append(" ".join(rest + ["test", "-x", "runGameTest"] + args.split()))
            notes.append(f"scoped to {len(classes)} test class(es) from {len(changed)} changed file(s) and last failures")
        else:
            out.append(" ".join(rest + ["compileJava", "compileTestJava"]))
            notes.append("no test class matches the changes since the last run: compiled only")
    if game:
        if gametest:
            out.append(" ".join(rest + ["runGametest"]))
            notes.append("game tests run: blocks, assets or game tests changed")
        else:
            notes.append("game tests skipped: no block, asset or game-test change")
print("; ".join(notes))
print(" && ".join(out) if out else "true")

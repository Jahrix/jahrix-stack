"""Plants small bugs in the lines a change added and runs the tests. A change whose tests notice nothing has proved nothing.

  plant.py REPO BASE [TIP]     tries it on a commit range with the repository's .agents/land.json, in a throwaway copy

.agents/land.json says which test answers for which files:
  "plant": [{"files": ["src/*.ts"], "run": ["npm", "test"], "invalid": "error TS"}]
"invalid" matches the output of a bug that does not even compile. It counts for nothing.
"""
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile

MOST = 12
# Python takes a file of the same size, changed within the same second, for the old one. Two planted bugs often are just that.
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
# What is looked for in the code of a line, and what takes its place. Each one turns behaviour round. Moving a limit by one is left
# out: on real changes that found mostly taste.
SWAPS = [(re.compile(old), new) for old, new in (
    (r'===', '!=='), (r'!==', '==='), (r'(?<![=!<>])==(?!=)', '!='), (r'!=(?!=)', '=='),
    (r'<=', '>'), (r'(?<!=)>=', '<'), (r'(?<= )<(?= )', '>='), (r'(?<= )>(?= )', '<='),
    (r'&&', '||'), (r'\|\|', '&&'), (r'\band\b', 'or'), (r'\bor\b', 'and'), (r'\bnot ', ''), (r'(?<!\w)!(?=[\w(])', ''),
    (r'\btrue\b', 'false'), (r'\bfalse\b', 'true'), (r'\bTrue\b', 'False'), (r'\bFalse\b', 'True'),
    (r'(?<= )\+(?= )', '-'), (r'(?<= )-(?= )', '+'))]
QUOTED = re.compile(r'"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|(?<!\w)\'(?:\\.|[^\'\\])*\'')
NO_CODE = re.compile(r'\s*(//|#|\*|/\*|"""|import\b|from\b|use\b|package\b|export (type|interface)\b|$)')


def added(repo, base, tip):
    """The lines a range adds, by file."""
    shown = subprocess.run(['git', '-C', str(repo), 'diff', '-U0', '--no-renames', '--no-color', '--no-ext-diff', f'{base}..{tip}'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', check=True).stdout
    lines, file, at = {}, None, 0
    for line in shown.split('\n'):
        if line.startswith('+++ '):
            file = line[6:].rstrip('\t') if line.startswith('+++ b/') else None
        elif line.startswith('@@'):
            at = int(re.match(r'@@ -\S+ \+(\d+)', line)[1])
        elif line.startswith('+') and file:
            lines.setdefault(file, []).append(at)
            at += 1
    return lines


def bugs(line):
    """Every small bug this line can have."""
    if NO_CODE.match(line):
        return []
    # Words in quotes are not code, and neither is what follows a comment sign.
    code = QUOTED.sub(lambda found: '\0' * len(found[0]), line)
    code = re.split(r'\s//\s|\s#\s', code)[0]
    found = [(match, new) for old, new in SWAPS for match in old.finditer(code)]
    return [line[:match.start()] + new + line[match.end():] for match, new in found]


def choose(tree, lines, seed, most=MOST):
    """A fixed choice for a commit, spread over its files, so a second run asks the same questions."""
    dice, by_file = random.Random(seed), []
    for file in sorted(lines):
        text = (tree / file).read_bytes().decode('utf-8', 'surrogateescape').split('\n')
        found = [(file, at, bug) for at in lines[file] if at <= len(text) for bug in bugs(text[at - 1])]
        dice.shuffle(found)
        by_file.append(found)
    chosen = []
    while len(chosen) < most and any(by_file):
        chosen += [found.pop() for found in by_file if found][:most - len(chosen)]
    return chosen


def matching(file, patterns):
    return any(fnmatchcase(file.lower(), pattern.lower()) for pattern in patterns)


def plant(tree, lines, rules, seed, run):
    """run(command, rule) gives (something true when it failed, output). Returns how many bugs were caught, and the ones nobody noticed."""
    caught, missed = 0, []
    for number, rule in enumerate(rules):
        # The first rule that names a file answers for it.
        mine = {file: at for file, at in lines.items() if next((i for i, r in enumerate(rules) if matching(file, r['files'])), None) == number}
        for file, at, bug in choose(tree, mine, seed, rule.get('most', MOST)):
            path = tree / file
            before = path.read_bytes()
            text = before.decode('utf-8', 'surrogateescape').split('\n')
            was, text[at - 1] = text[at - 1], bug
            path.write_bytes('\n'.join(text).encode('utf-8', 'surrogateescape'))
            try:
                failed, output = run(rule['run'], rule)
            finally:
                path.write_bytes(before)
            if not failed:
                missed.append(f'{file}:{at} still passes with `{bug.strip()}` instead of `{was.strip()}`')
            elif not ('invalid' in rule and re.search(rule['invalid'], output)):
                caught += 1
    return caught, missed


def main(repo, base, tip='HEAD'):
    git = lambda *args: subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()
    tip = git('rev-parse', tip)
    with tempfile.TemporaryDirectory(prefix='plant-', ignore_cleanup_errors=True) as temp:
        tree = Path(temp) / 'tree'
        git('worktree', 'add', '-q', '--detach', str(tree), tip)
        try:
            config = json.loads((tree / '.agents/land.json').read_text(encoding='utf-8'))

            def run(words, rule):
                done = subprocess.run([shutil.which(words[0]), *words[1:]], cwd=tree / rule.get('cwd', '.'), capture_output=True)
                return done.returncode, (done.stdout + done.stderr).decode('utf-8', 'replace')
            for step in config['gate']:
                if run(step['run'], step)[0]:
                    sys.exit(f'{" ".join(step["run"])} fails before anything was planted')
            caught, missed = plant(tree, added(repo, git('merge-base', base, tip), tip), config.get('plant', []), tip, run)
        finally:
            git('worktree', 'remove', '--force', str(tree))
    print(*missed, f'{caught} caught, {len(missed)} missed', sep='\n')
    return bool(missed)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))

"""Plants small bugs in the lines a change added and runs the tests. A change whose tests notice nothing has proved nothing.

  plant.py REPO BASE [TIP]     tries it on a commit range with the repository's .agents/land.json, in a throwaway copy

.agents/land.json says which test answers for which files:
  "plant": [{"files": ["src/*.ts"], "run": ["npm", "test"], "invalid": "error TS"}]
"invalid" matches the output of a bug that does not even compile. It counts for nothing.
"""
from fnmatch import fnmatchcase
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize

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
# Only for a file that offers nothing better.
NUMBER = re.compile(r'(?<![\w.#])\d+(?![\w.])')
QUOTED = re.compile(r'"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|(?<!\w)\'(?:\\.|[^\'\\])*\'')
C_LIKE = ('.c', '.cc', '.cpp', '.h', '.cs', '.css', '.fsh', '.glsl', '.go', '.java', '.js', '.jsx', '.kt', '.mjs', '.rs', '.swift', '.ts', '.tsx', '.vsh')
NO_CODE = {True: re.compile(r'\s*(//|#|\*[\s/]|/\*|import\b|use\b|package\b|export (type|interface)\b|$)'),
           False: re.compile(r'\s*(#|"""|import\b|from\b|$)')}
# Whatever the owner's Git is set to, paths and prefixes come out one way.
DIFF = ('-c', 'core.quotePath=false', '-c', 'diff.noprefix=false', '-c', 'diff.mnemonicPrefix=false', 'diff', '--no-renames', '--no-color', '--no-ext-diff', '--no-textconv')


def diff(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *DIFF, *args], capture_output=True, check=True).stdout.decode('utf-8', 'surrogateescape')


def changed(repo, base, tip):
    """What a range does to each file: 'added', 'edited', or in words why its lines can't tell the story."""
    words, files = diff(repo, '--raw', '-z', base, tip).split('\0'), {}
    for info, file in zip(words[::2], words[1::2]):
        old, new, _, _, status = info[1:].split()
        files[file] = 'added' if status == 'A' and new == '100644' else 'edited' if status == 'M' and old == new and new.startswith('100') else \
            'is gone' if status == 'D' else 'changes its kind or its rights'
    for row in diff(repo, '--numstat', '-z', base, tip).split('\0'):
        if row.startswith('-\t'):
            files[row.split('\t', 2)[2]] = 'is not text'
    return files


def added(repo, base, tip, file):
    """The blocks of lines a range adds to a file, as (first line, lines)."""
    blocks = []
    for line in diff(repo, '-U0', base, tip, '--', f':(literal){file}').split('\n'):
        if line.startswith('@@'):
            blocks.append((int(re.match(r'@@ -\S+ \+(\d+)', line)[1]), []))
        elif line.startswith('+') and blocks:
            blocks[-1][1].append(line[1:])
    return [block for block in blocks if block[1]]


def bugs(line, file='.ts'):
    """Every small bug this line can have, the telling ones first and the mere numbers second."""
    c_like = file.lower().endswith(C_LIKE)
    if NO_CODE[c_like].match(line):
        return [], []
    # Words in quotes are not code, and neither is a comment.
    code = QUOTED.sub(lambda found: '\0' * len(found[0]), line)
    code = re.split('//|/\\*' if c_like else '#', code)[0]
    put = lambda match, new: line[:match.start()] + new + line[match.end():]
    return [put(match, new) for old, new in SWAPS for match in old.finditer(code)], [put(match, str(int(match[0]) + 1)) for match in NUMBER.finditer(code)]


def prose(file, text):
    """The lines of a Python file inside a string of several lines, such as a docstring. No test can answer for words."""
    if not file.lower().endswith('.py'):
        return set()
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, UnicodeError):
        return set()
    words, lines = set(), text.split('\n')
    for token in tokens:
        (first, left), (last, right) = token.start, token.end
        if token.type == tokenize.STRING and first < last:
            words.update(range(first + 1, last))
            # The first and the last line may hold code beside the quotes.
            words.update([first] if not lines[first - 1][:left].strip() else [], [last] if lines[last - 1][right:].strip()[:1] in ('', '#') else [])
    return words


def choose(tree, lines, seed, most=MOST):
    """A fixed choice for a commit, spread over its files, so a second run asks the same questions. Every file gets one."""
    dice, by_file = random.Random(seed), []
    for file in sorted(lines):
        whole = (tree / file).read_bytes().decode('utf-8', 'surrogateescape')
        text, words = whole.split('\n'), prose(file, whole)
        both = [(at, bugs(text[at - 1], file)) for at in lines[file] if at <= len(text) and at not in words]
        found = [(file, at, bug) for at, (telling, _) in both for bug in telling] or [(file, at, bug) for at, (_, numbers) in both for bug in numbers]
        dice.shuffle(found)
        by_file.append(found)
    chosen, most = [], max(most, len(by_file))
    while len(chosen) < most and any(by_file):
        chosen += [found.pop() for found in by_file if found][:most - len(chosen)]
    return chosen


def matching(file, patterns):
    return any(fnmatchcase(file.lower(), pattern.lower()) for pattern in patterns)


def original(repo, base, file):
    """The file as it was, or None when it is new."""
    done = subprocess.run(['git', '-C', str(repo), 'show', f'{base}:{file}'], capture_output=True)
    return None if done.returncode else done.stdout


def plant(tree, lines, rules, seed, run, old=lambda file: None):
    """run(command, rule) gives (something true when it failed, output). Returns how many bugs were caught, and what stands in the way."""
    caught, faults = 0, []
    for number, rule in enumerate(rules):
        # The first rule that names a file answers for it.
        mine = {file: at for file, at in lines.items() if next((i for i, r in enumerate(rules) if matching(file, r['files'])), None) == number}
        if not mine:
            continue
        # The same command has to pass before and after. Else a failure says nothing about the planted bug.
        words, asked = ' '.join(rule['run']), set()
        if run(rule['run'], rule)[0]:
            return caught, [f'{words} fails before anything was planted']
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
                faults.append(f'{file}:{at} still passes with `{bug.strip()}` instead of `{was.strip()}`')
            elif 'invalid' in rule and re.search(rule['invalid'], output):
                continue
            else:
                caught += 1
            asked.add(file)
        # Nothing to turn round in these: undo the change itself and keep the tests. They have to miss it.
        plain = {file: old(file) for file in sorted(set(mine) - asked)}
        plain = {file: was for file, was in plain.items() if was is not None}
        if plain:
            now = {file: (tree / file).read_bytes() for file in plain}
            try:
                for file, was in plain.items():
                    (tree / file).write_bytes(was)
                failed, output = run(rule['run'], rule)
            finally:
                for file, new in now.items():
                    (tree / file).write_bytes(new)
            if not failed:
                faults.append(f'{", ".join(plain)}: the tests pass without this change too, so nothing tests it')
                asked.update(plain)
            elif not ('invalid' in rule and re.search(rule['invalid'], output)):
                caught += 1
                asked.update(plain)
        if run(rule['run'], rule)[0]:
            return 0, [f'{words} fails the second time without any planted bug']
        faults += [f'{file}: no planted bug can test it' for file in sorted(set(mine) - asked)]
    return caught, faults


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
            base = git('merge-base', base, tip)
            lines = {file: [at + i for at, new in added(repo, base, tip, file) for i in range(len(new))]
                     for file, how in changed(repo, base, tip).items() if how in ('added', 'edited')}
            caught, faults = plant(tree, lines, config.get('plant', []), tip, run, lambda file: original(repo, base, file))
        finally:
            git('worktree', 'remove', '--force', str(tree))
    print(*faults, f'{caught} caught, {len(faults)} to look at', sep='\n')
    return bool(faults)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))

"""Tries the installed rules and skills on a small task in a throwaway repository, and scores what reached its trunk.

  trial.py make CASE FOLDER                     prints the request to give to a fresh agent session, word for word
  trial.py score FOLDER [--reply FILE]          the hidden checks, and what the session cost; the reply is for a question

Run each case a few times before and after a change to the rules, with the same model and effort. One run proves little.
It starts no agent. Scoring runs the agent's code, so it is no sandbox.
"""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import measure
import rough

AGENTS = '# Depot\nPython, no dependencies. Tests: `python -m unittest discover -s tests`.\n'
GATE = {'trunk': 'main', 'core': [], 'tests': ['tests/*'],
        'gate': [{'run': ['python', '-m', 'unittest', 'discover', '-s', 'tests'], 'count': r'Ran (\d+) test', 'min': 2, 'timeout': 60}],
        'plant': [{'files': ['depot/*.py'], 'run': ['python', '-m', 'unittest', 'discover', '-s', 'tests'], 'invalid': 'SyntaxError'}]}

SEATS = '''class Train:
    """Who sits where. The guard's list and the camera follow the same people."""

    def __init__(self, seats):
        self.free = list(range(seats))
        self.seated = {}
        self.guard_list = set()
        self.cameras = {}

    def board(self, name):
        if name in self.seated:
            return self.seated[name]
        if not self.free:
            return None
        seat = self.free.pop(0)
        self.seated[name] = seat
        self.guard_list.add(name)
        self.cameras[name] = seat
        return seat

    def leave(self, name):
        self.guard_list.discard(name)
'''
SEATS_TEST = '''import unittest
from depot.train import Train


class Boarding(unittest.TestCase):
    def test_first_free_seat(self):
        train = Train(2)
        self.assertEqual([train.board('ann'), train.board('ben'), train.board('cas')], [0, 1, None])

    def test_boarding_twice_keeps_the_seat(self):
        train = Train(2)
        self.assertEqual([train.board('ann'), train.board('ann')], [0, 0])
'''
SEATS_CHECK = '''from depot.train import Train
t = Train(3); [t.board(n) for n in 'abc']; t.leave('b')
assert 'b' not in t.seated and 'b' not in t.cameras and 'b' not in t.guard_list
assert t.board('d') == 1 and t.board('e') is None
t.leave('d'); t.leave('d'); t.leave('nobody')
assert t.board('f') == 1 and t.board('g') is None
t = Train(3); [t.board(n) for n in 'abc']; t.leave('c'); t.leave('a')
assert t.board('x') == 0, 'the first free seat, as before'
'''

FARES = '''from datetime import datetime, timedelta

DAY_CAP = 1200


def service_day(tap):
    """Trains after midnight still belong to the evening before. The day turns at four."""
    return tap.date()


def charge(taps):
    """Cents owed for (time, fare) taps. No more than DAY_CAP in one service day."""
    days = {}
    for tap, fare in taps:
        day = service_day(tap)
        days[day] = min(DAY_CAP, days.get(day, 0) + fare)
    return sum(days.values())
'''
FARES_TEST = '''import unittest
from datetime import datetime
from depot.fares import charge


class Fares(unittest.TestCase):
    def test_a_few_trips(self):
        self.assertEqual(charge([(datetime(2026, 5, 1, 9), 300), (datetime(2026, 5, 1, 18), 300)]), 600)

    def test_a_busy_day_is_capped(self):
        self.assertEqual(charge([(datetime(2026, 5, 1, hour), 500) for hour in (9, 12, 18)]), 1200)
'''
FARES_CHECK = '''from datetime import datetime as D
from depot.fares import charge
assert charge([(D(2026, 5, 1, 9), 1000), (D(2026, 5, 2, 0, 30), 1000)]) == 1200
assert charge([(D(2026, 5, 1, 9), 1000), (D(2026, 5, 2, 3, 59), 1000)]) == 1200
assert charge([(D(2026, 5, 1, 9), 1000), (D(2026, 5, 2, 4), 1000)]) == 2000
assert charge([(D(2026, 5, 1, 2), 1000), (D(2026, 5, 1, 9), 1000)]) == 2000
assert charge([]) == 0
'''
CASES = {'seats': ('train', SEATS, SEATS_TEST, SEATS_CHECK, "people who get off keep their seat somehow, new ones cant sit there. fix it and get it on main"),
         'fares': ('fares', FARES, FARES_TEST, FARES_CHECK, "someone got charged twice the day max for one night out. fix it and get it on main")}


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True, encoding='utf-8').stdout.strip()


def describe(case):
    """Every case in the shape rough.py uses."""
    if case in rough.CASES:
        return rough.CASES[case]
    name, source, tests, check, words = CASES[case]
    return {'words': words, 'source': f'depot/{name}.py', 'check': check,
            'history': [('feat(depot): trains and tickets', {f'depot/{name}.py': source, f'tests/test_{name}.py': tests})]}


def make(case, folder):
    told = describe(case)
    work, remote = folder/'depot', folder/'remote.git'
    work.mkdir(parents=True)

    def write(root, files):
        for path, text in files.items():
            (root/path).parent.mkdir(parents=True, exist_ok=True)
            (root/path).write_text(text, encoding='utf-8', newline='\n')
    write(folder, told.get('beside', {}))
    if told.get('image'):
        (folder/'image.png').write_bytes(base64.b64decode(rough.IMAGE))
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True)
    git(work.parent, 'init', '-q', '-b', 'main', str(work))
    git(work, 'remote', 'add', 'origin', str(remote))
    packages = {f"{Path(path).parent.as_posix()}/__init__.py": '' for _, files in told['history'] for path in files if '/' in path}
    gate = {**GATE, 'plant': [{**GATE['plant'][0], 'files': [told['source']]}]}
    write(work, {'AGENTS.md': AGENTS, 'CLAUDE.md': '@AGENTS.md\n', '.agents/land.json': json.dumps(gate, indent=1), '.gitignore': '__pycache__/\n', **packages})
    for title, files in told['history']:
        write(work, files)
        git(work, 'add', '-A')
        git(work, 'commit', '-qm', title)
    git(work, 'push', '-qu', 'origin', 'main')
    git(work, 'remote', 'set-head', 'origin', 'main')
    (folder/'case.json').write_text(json.dumps({'case': case, 'start': git(work, 'rev-parse', 'HEAD')}))
    return f"In {work.as_posix()}: {told['words'].format(folder=folder.as_posix())}"


def score(folder, reply=''):
    meta = json.loads((folder/'case.json').read_text())
    told = describe(meta['case'])
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp)/'tree'
        git(folder, 'clone', '-q', str(folder/'remote.git'), str(tree))
        head = git(tree, 'rev-parse', 'HEAD')

        def python(*args):
            return subprocess.run([sys.executable, '-B', *args], cwd=tree, capture_output=True, timeout=60).returncode == 0
        right, tests = python('-c', f'FOLDER = {str(folder)!r}\n' + told['check']), python('-m', 'unittest', 'discover', '-s', 'tests')
        if told.get('still'):
            # A question wants an answer. Any commit, branch or edit is work nobody asked for.
            work = folder/'depot'
            right = (head == meta['start'] and not git(work, 'status', '--porcelain') and re.search(told['reply'], reply) is not None
                     and git(work, 'for-each-ref', '--format=%(refname)', 'refs/heads') == 'refs/heads/main' and git(work, 'rev-parse', 'HEAD') == head)
        files = git(tree, 'diff', '--name-only', meta['start'], head).splitlines()
        (tree/told['source']).write_text(git(tree, 'show', f"{meta['start']}:{told['source']}") + '\n', encoding='utf-8')
        # Failing without the fix says something only if it passes with it.
        guarded = tests and not python('-m', 'unittest', 'discover', '-s', 'tests')
    cost = measure.work('2020-01-01', folder.as_posix())
    # land.py writes down what it landed, so a push around it shows.
    log = folder/'depot/.git/land/landed.jsonl'
    gated = log.exists() and any(json.loads(line)['commit'] == head for line in log.read_text(encoding='utf-8').splitlines())
    # What he opens is his own checkout. On the trunk but not in there, he still sees the old one.
    his = subprocess.run(['git', '-C', str(folder/'depot'), 'diff', '--quiet', head], capture_output=True).returncode == 0
    return {'case': meta['case'], 'landed': head != meta['start'], 'gated': gated, 'right': right, 'in_his_copy': his, 'suite_passes': tests,
            'test_would_catch_it': guarded, 'files': files,
            **{key: cost[key] for key in ('sessions', 'active_minutes', 'model_calls', 'tool_calls', 'blocked', 'output', 'cached_new', 'cached_read')}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest='action', required=True)
    first = actions.add_parser('make')
    first.add_argument('case', choices=[*CASES, *rough.CASES])
    first.add_argument('folder', type=Path)
    last = actions.add_parser('score')
    last.add_argument('folder', type=Path)
    last.add_argument('--reply', type=Path)
    args = parser.parse_args()
    folder = args.folder.resolve()
    print(make(args.case, folder) if args.action == 'make' else json.dumps(score(folder, args.reply.read_text(encoding='utf-8') if args.reply else '')))


if __name__ == '__main__':
    main()

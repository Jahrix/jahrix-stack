"""land.py against real throwaway repositories. Each test names one way an unchecked commit could reach the trunk."""
import contextlib
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import land

# The gate of the fixture: fails when any file says "bug", or when "left" and "right" are both there.
CHECK = '''import pathlib, sys
files = [p for p in pathlib.Path("src").iterdir()]
if any("bug" in p.read_text() for p in files) or {"left", "right"} <= {p.name for p in files}: sys.exit(1)
print("ran", len(files))
'''


def git(folder, *args):
    done = subprocess.run(['git', '-C', str(folder), '-c', 'user.name=T', '-c', 'user.email=t@example.invalid',
                           '-c', 'core.hooksPath=/dev/null', *args],
                          capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return done.stdout.strip()


class Land(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo, self.remote = self.root / 'work', self.root / 'remote.git'
        git(self.root, 'init', '-q', '--bare', '-b', 'main', str(self.remote))
        git(self.root, 'init', '-q', '-b', 'main', str(self.repo))
        for key, value in (('user.name', 'T'), ('user.email', 't@example.invalid'), ('core.hooksPath', str(self.root / 'none')),
                           ('core.autocrlf', 'false'), ('commit.gpgsign', 'false')):
            git(self.repo, 'config', key, value)
        git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        self.write('src/base', 'fine')
        self.write('check.py', CHECK)
        self.write(land.CONFIG, json.dumps(self.config()))
        self.commit('base')
        git(self.repo, 'push', '-q', 'origin', 'main')

    def config(self, **changes):
        step = {'run': [sys.executable, 'check.py'], 'count': r'ran (\d+)', 'min': 1, 'timeout': 60}
        return {'trunk': 'main', 'core': ['src/core*'], 'gate': [{**step, **changes}]}

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def commit(self, title):
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', title)

    def branch(self, name, files, reviewed=True, start='main'):
        git(self.repo, 'checkout', '-q', '-b', name, start)
        for file, text in files.items():
            self.write(file, text)
        self.commit(name)
        git(self.repo, 'checkout', '-q', 'main')
        if reviewed:
            self.review(name)

    def review(self, name, result='PASS', builder='codex', reviewer='opus', evidence='- ran check.py, 2 files, exit 0'):
        file = self.root / 'evidence.md'
        file.write_text(evidence, encoding='utf-8')
        return self.call('verdict', str(self.repo), name, result, '--builder', builder, '--reviewer', reviewer, '--evidence', str(file))

    def call(self, *args):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return land.main(list(args))

    def land(self, *branches, push=True, more=()):
        return self.call('run', str(self.repo), *branches, *(['--push'] if push else []), *more)

    def trunk(self):
        return git(self.remote, 'rev-parse', 'main')

    def files(self):
        return set(git(self.remote, 'ls-tree', '--name-only', 'main:src').splitlines())

    def refuses(self, *branches, saying, **options):
        before = self.trunk()
        self.assertNotEqual(self.land(*branches, **options), 0)
        self.assertIn(saying, self.out.getvalue())
        self.assertEqual(self.trunk(), before)

    def test_reviewed_branches_land_as_plain_commits(self):
        self.branch('a', {'src/a': 'ok'})
        self.branch('b', {'src/b': 'ok'})
        self.assertEqual(self.land('a', 'b'), 0, self.out.getvalue())
        self.assertEqual(self.files(), {'base', 'a', 'b'})
        self.assertEqual(git(self.remote, 'rev-list', '--merges', '--count', 'main'), '0')

    def test_without_push_nothing_leaves(self):
        self.branch('a', {'src/a': 'ok'})
        before = self.trunk()
        self.assertEqual(self.land('a', push=False), 0)
        self.assertEqual(self.trunk(), before)

    def test_an_unreviewed_or_failed_branch_is_refused(self):
        self.branch('a', {'src/a': 'ok'}, reviewed=False)
        self.refuses('a', saying='nobody has reviewed')
        self.review('a', result='FAIL')
        self.refuses('a', saying='says FAIL')

    def test_a_commit_after_the_review_voids_it(self):
        self.branch('a', {'src/a': 'ok'})
        git(self.repo, 'checkout', '-q', 'a')
        self.write('src/a2', 'ok')
        self.commit('more')
        git(self.repo, 'checkout', '-q', 'main')
        self.refuses('a', saying='nobody has reviewed')

    def test_nobody_reviews_their_own_work_or_without_evidence(self):
        self.branch('a', {'src/a': 'ok'}, reviewed=False)
        self.assertEqual(self.review('a', builder='Opus', reviewer='opus '), 2)
        self.assertEqual(self.review('a', evidence='looks good'), 2)
        self.refuses('a', saying='nobody has reviewed')

    def test_a_bad_branch_goes_back_and_the_others_land(self):
        for name, text in (('a', 'ok'), ('bad', 'bug'), ('c', 'ok')):
            self.branch(name, {f'src/{name}': text})
        self.assertEqual(self.land('a', 'bad', 'c'), 1)
        self.assertEqual(self.files(), {'base', 'a', 'c'})
        self.assertIn('sent back: bad', self.out.getvalue())

    def test_two_good_branches_that_break_together_do_not_both_land(self):
        self.branch('left', {'src/left': 'ok'})
        self.branch('right', {'src/right': 'ok'})
        self.assertEqual(self.land('left', 'right'), 1)
        self.assertEqual(self.files(), {'base', 'left'})

    def test_a_gate_that_ran_nothing_is_not_green(self):
        self.write(land.CONFIG, json.dumps(self.config(min=50)))
        self.commit('stricter')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('a', {'src/a': 'ok'})
        self.refuses('a', saying='at least 50 expected')

    def test_a_branch_cannot_loosen_its_own_gate(self):
        loose = {**self.config(), 'gate': [{'run': [sys.executable, '-c', 'print("ran 9")'], 'count': r'ran (\d+)', 'min': 1}]}
        self.branch('a', {'src/a': 'bug', land.CONFIG: json.dumps(loose)})
        self.refuses('a', saying='failed with 1')
        self.refuses('a', saying='choose its own gate', more=['--bootstrap'])

    def test_core_changes_land_alone(self):
        for name in ('a', 'core1', 'b'):
            self.branch(name, {f'src/{name}': 'ok'})
        self.assertEqual(self.land('a', 'core1', 'b'), 0, self.out.getvalue())
        self.assertEqual(len([line for line in self.out.getvalue().splitlines() if line.startswith('landed')]), 3)

    def test_a_trunk_that_moved_during_the_gate_is_not_overwritten(self):
        other = self.root / 'other'
        git(self.root, 'clone', '-q', str(self.remote), str(other))
        self.branch('a', {'src/a': 'ok'})
        gate = land.Landing.gate

        def moved(landing, tree, commit):
            (other / 'src/theirs').write_text('ok')
            git(other, 'add', '-A')
            git(other, 'commit', '-q', '-m', 'theirs')
            git(other, 'push', '-q', 'origin', 'main')
            return gate(landing, tree, commit)
        land.Landing.gate = moved
        self.addCleanup(setattr, land.Landing, 'gate', gate)
        self.assertEqual(self.land('a'), 2)
        self.assertEqual(self.files(), {'base', 'theirs'})

    def test_one_writer_at_a_time_and_the_lock_goes_away(self):
        self.branch('a', {'src/a': 'ok'})
        lock = land.state(self.repo) / 'lock'
        lock.write_text('pid 1')
        self.refuses('a', saying='another landing')
        lock.unlink()
        self.assertEqual(self.land('a'), 0)
        self.assertFalse(lock.exists())

    def test_a_conflict_goes_back(self):
        self.branch('a', {'src/same': 'one'})
        self.branch('b', {'src/same': 'two'})
        self.assertEqual(self.land('a', 'b'), 1)
        self.assertIn('sent back: b: conflicts', self.out.getvalue())

    def test_a_gate_that_edits_or_hangs_fails(self):
        for code, options, saying in (('open("check.py","a").write("#")', {}, 'changed the files'),
                                      ('import time; time.sleep(30)', {'timeout': 1}, 'took longer')):
            with self.subTest(saying):
                self.write(land.CONFIG, json.dumps(self.config(run=[sys.executable, '-c', code + '; print("ran 3")'], **options)))
                self.commit(saying)
                git(self.repo, 'push', '-q', 'origin', 'main')
                name = saying.replace(' ', '-')
                self.branch(name, {f'src/{name}': 'ok'})
                self.refuses(name, saying=saying)

    def test_an_unusable_config_is_refused(self):
        for bad in ('{', '{}', '{"trunk":"main","gate":[]}', '{"trunk":"main","gate":[{"run":["true"]}]}',
                    '{"trunk":"main","gate":[{"run":["x"],"count":"ran","min":1}]}',
                    '{"trunk":"main","gate":[{"run":["x"],"count":"(1)","min":0}]}'):
            with self.subTest(bad), self.assertRaises(land.Refused):
                land.parse_config(bad)

    def test_any_mix_of_branches_keeps_the_trunk_green(self):
        """Fixed seeds, so a failure repeats. The trunk ends with exactly the good branches."""
        for seed in range(3):
            with self.subTest(seed=seed):
                dice, names = random.Random(seed), []
                for number in range(5):
                    name = f's{seed}n{number}'
                    self.branch(name, {f'src/{"core" if dice.random() < .2 else ""}{name}': 'bug' if dice.random() < .4 else 'ok'})
                    names.append(name)
                self.land(*names)
                git(self.repo, 'fetch', '-q', 'origin')
                texts = {name: git(self.repo, 'grep', '-l', '', name, '--', f'src/*{name}') for name in names}
                good = {name for name in names if 'bug' not in git(self.repo, 'show', texts[name])}
                self.assertEqual({file.removeprefix('core') for file in self.files() if f's{seed}n' in file}, good)


if __name__ == '__main__':
    unittest.main()

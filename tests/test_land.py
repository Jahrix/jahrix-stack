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
print("ran", len(files))
if any("bug" in p.read_text() for p in files) or {"left", "right"} <= {p.name for p in files}: sys.exit(1)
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
        (land.state(self.repo) / f"verdict-{git(self.repo, 'rev-parse', 'a')}.json").write_text('{"res')
        self.refuses('a', saying='nothing readable')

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
        self.assertEqual(self.review('a', builder=' '), 2)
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

    def test_one_writer_at_a_time_and_a_crash_does_not_block_the_next(self):
        self.branch('a', {'src/a': 'ok'})
        lock = land.state(self.repo)
        with land.only_writer(lock):
            self.refuses('a', saying='another landing')
        code = f'import os, sys; sys.path.insert(0, {str(Path(land.__file__).parent)!r}); import land, pathlib; ' \
               f'land.only_writer(pathlib.Path({str(lock)!r})).__enter__(); os._exit(9)'
        self.assertEqual(subprocess.run([sys.executable, '-c', code]).returncode, 9)
        self.assertEqual(self.land('a'), 0, self.out.getvalue())

    def test_a_new_gate_counts_for_the_very_next_branch(self):
        self.branch('strict', {land.CONFIG: json.dumps(self.config(min=3)), 'src/x': 'ok', 'src/y': 'ok'})
        self.branch('fewer', {'other': 'ok'}, reviewed=False)
        git(self.repo, 'checkout', '-q', 'fewer')
        git(self.repo, 'rm', '-q', 'src/base')
        self.commit('drops one')
        git(self.repo, 'checkout', '-q', 'main')
        self.review('fewer')
        self.assertEqual(self.land('strict', 'fewer'), 1)
        self.assertIn('ran 2 tests, at least 3', self.out.getvalue())
        self.assertEqual(self.files(), {'base', 'x', 'y'})

    def test_a_newly_protected_path_lands_alone_in_the_same_run(self):
        self.branch('protect', {land.CONFIG: json.dumps({**self.config(), 'core': ['src/p*']})})
        self.branch('p', {'src/p': 'ok'})
        self.branch('q', {'src/q': 'ok'})
        self.assertEqual(self.land('protect', 'p', 'q'), 0, self.out.getvalue())
        self.assertEqual(self.out.getvalue().count('landed:'), 3)

    def test_moving_the_gate_away_lands_alone(self):
        self.branch('a', {'src/a': 'ok'})
        git(self.repo, 'checkout', '-q', '-b', 'move', 'main')
        git(self.repo, 'mv', land.CONFIG, 'elsewhere.json')
        self.commit('move')
        git(self.repo, 'checkout', '-q', 'main')
        self.review('move')
        self.land('a', 'move')
        self.assertEqual(self.out.getvalue().count('landed:'), 2)

    def test_output_of_an_earlier_step_does_not_count(self):
        late = 'import time; time.sleep(1); print("." * 5000 + "ran 9", flush=True)'
        first = {'run': [sys.executable, '-c', f'import subprocess, sys; subprocess.Popen([sys.executable, "-c", {late!r}])']}
        empty = {'run': [sys.executable, '-c', 'import time; time.sleep(3)'], 'count': r'ran (\d+)', 'min': 1}
        self.write(land.CONFIG, json.dumps({'trunk': 'main', 'gate': [first, empty]}))
        self.commit('two steps')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('a', {'src/a': 'ok'})
        self.refuses('a', saying='ran 0 tests')

    def test_a_good_branch_that_repeats_a_bad_one_still_lands(self):
        self.branch('bad', {'src/same': 'ok'})
        self.branch('good', {'src/same': 'ok'})
        git(self.repo, 'checkout', '-q', 'bad')
        self.write('src/more', 'bug')
        self.commit('more')
        git(self.repo, 'checkout', '-q', 'main')
        self.review('bad')
        self.assertEqual(self.land('bad', 'good'), 1)
        self.assertEqual(self.files(), {'base', 'same'})

    def test_a_merge_commit_is_refused_instead_of_dropped(self):
        self.branch('a', {'src/a': 'ok'})
        self.branch('b', {'src/b': 'ok'})
        git(self.repo, 'checkout', '-q', 'a')
        git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge', 'b')
        git(self.repo, 'checkout', '-q', 'main')
        self.review('a')
        self.refuses('a', saying='has a merge commit')

    def test_a_good_branch_is_not_punished_for_clashing_with_a_bad_one(self):
        self.branch('bad', {'src/same': 'bug'})
        self.branch('good', {'src/same': 'ok'})
        self.assertEqual(self.land('bad', 'good'), 1)
        self.assertEqual(git(self.remote, 'show', 'main:src/same'), 'ok')

    def test_a_trunk_that_was_taken_back_is_not_restored(self):
        old = self.trunk()
        self.write('src/mistake', 'ok')
        self.commit('mistake')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('a', {'src/a': 'ok'})
        gate = land.Landing.gate

        def reverted(landing, tree, commit):
            git(self.remote, 'update-ref', 'refs/heads/main', old)
            return gate(landing, tree, commit)
        land.Landing.gate = reverted
        self.addCleanup(setattr, land.Landing, 'gate', gate)
        self.assertEqual(self.land('a'), 2)
        self.assertEqual(self.trunk(), old)

    def test_the_owners_signing_and_hooks_do_not_send_a_branch_back(self):
        self.branch('a', {'src/a': 'ok'})
        self.write('src/moved', 'ok')
        self.commit('moved')
        git(self.repo, 'push', '-q', 'origin', 'main')
        git(self.repo, 'config', 'commit.gpgsign', 'true')
        git(self.repo, 'config', 'gpg.program', 'no-such-signer')
        self.assertEqual(self.land('a'), 0, self.out.getvalue())

    def test_a_process_left_behind_does_not_hold_the_gate(self):
        code = ('import subprocess, sys; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"]); print("ran 3")')
        self.write(land.CONFIG, json.dumps(self.config(run=[sys.executable, '-c', code], timeout=15)))
        self.commit('leaves one')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('a', {'src/a': 'ok'})
        self.assertEqual(self.land('a'), 0, self.out.getvalue())

    def test_a_program_of_the_repository_is_found_in_the_tested_copy(self):
        self.assertIsNone(land.program('gone/tool', self.root))
        name = 'tool.cmd' if land.os.name == 'nt' else 'tool'
        (self.root / 'bin').mkdir()
        tool = self.root / 'bin' / name
        tool.write_text('exit 0')
        tool.chmod(0o755)
        self.assertEqual(Path(land.program(f'bin/{name}', self.root)), tool.resolve())
        self.assertIsNone(land.program(name, self.root / 'bin'))

    def test_core_paths_match_in_any_case(self):
        self.branch('a', {'src/a': 'ok'})
        self.branch('b', {'src/CORE9': 'ok'})
        self.assertEqual(self.land('a', 'b'), 0, self.out.getvalue())
        self.assertEqual(self.out.getvalue().count('landed:'), 2)

    def proving(self):
        """A repository whose own tests can answer for app/*.py."""
        gate = {'run': [sys.executable, '-m', 'unittest', 'discover', '-s', 'spec'], 'count': r'Ran (\d+) test', 'min': 1, 'timeout': 60}
        self.write('spec/test_old.py', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n')
        self.write('app/old.py', 'OLD = 1\n')
        self.write(land.CONFIG, json.dumps({'trunk': 'main', 'core': ['app/core*'], 'tests': ['spec/*'], 'gate': [gate],
                                            'plant': [{'files': ['app/*.py'], 'run': gate['run']}]}))
        self.commit('proving')
        git(self.repo, 'push', '-q', 'origin', 'main')

    ADULT = 'def adult(age, member):\n    return age >= 18 and member\n'

    def spec(self, *cases):
        return ('import sys, unittest\nsys.path.insert(0, "app")\nfrom adult import adult\nclass A(unittest.TestCase):\n    def test_a(self):\n'
                + ''.join(f'        self.assertIs(adult({case}), {want})\n' for case, want in cases))

    def test_a_branch_whose_tests_catch_every_planted_bug_lands_without_a_review(self):
        self.proving()
        good = self.spec(('18, True', True), ('17, True', False), ('18, False', False))
        self.branch('good', {'app/adult.py': self.ADULT, 'spec/test_adult.py': good, 'notes.md': 'x'}, reviewed=False)
        self.assertEqual(self.land('good'), 0, self.out.getvalue())

    def test_a_branch_whose_tests_notice_nothing_goes_back_and_is_told_why(self):
        self.proving()
        self.branch('weak', {'app/adult.py': self.ADULT, 'spec/test_adult.py': self.spec(('18, True', True))}, reviewed=False)
        self.refuses('weak', saying='its tests catch 1 planted bugs, but not all')
        self.assertIn('app/adult.py:2 still passes with `return age >= 18 or member`', self.out.getvalue())
        self.review('weak')
        self.assertEqual(self.land('weak'), 0, self.out.getvalue())

    def test_what_a_planted_bug_cannot_answer_for_needs_a_review(self):
        self.proving()
        old = 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n'
        for name, files, why in (('softer', {'spec/test_old.py': old}, 'changes an existing test'), ('core', {'app/core.py': 'A = 1\n'}, 'touches the core'),
                                 ('other', {'app/run.sh': 'rm x\n'}, 'no planted bug can test app/run.sh')):
            with self.subTest(name):
                self.branch(name, files, reviewed=False)
                self.refuses(name, saying=why)

    def test_a_line_that_switches_a_whole_test_file_off_needs_a_review(self):
        self.proving()
        text = (self.repo / 'spec/test_old.py').read_text(encoding='utf-8')
        self.branch('off', {'spec/test_old.py': text.replace('class T', 'import os\nif os: raise unittest.SkipTest("later")\nclass T')}, reviewed=False)
        self.refuses('off', saying='changes an existing test')

    def test_nothing_put_into_an_old_test_file_lands_unseen(self):
        """Two ways the second review got past a rule that tried to tell harmless additions from others."""
        self.proving()
        old = (self.repo / 'spec/test_old.py').read_text(encoding='utf-8')
        for name, text in (('return', old.replace('        self.assert', '        # early\n        return\n        self.assert')),
                           ('twin', old + '    def test_a(self):\n        pass\n')):
            with self.subTest(name):
                self.branch(name, {'spec/test_old.py': text}, reviewed=False)
                self.refuses(name, saying='New tests go in a new file')

    def test_a_branch_that_runs_fewer_tests_than_the_trunk_needs_a_review(self):
        self.proving()
        for name in 'xy':
            self.write(f'app/{name}.py', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n')
        self.write('spec/test_all.py', 'import sys\nsys.path.insert(0, "app")\nfrom x import T as X\nfrom y import T as Y\n')
        self.commit('tests beside the code')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('fewer', {'app/y.py': 'import unittest\nclass T(unittest.TestCase):\n    pass\n'}, reviewed=False)
        self.refuses('fewer', saying='fewer tests than the trunk: [2] instead of [3]')

    def test_a_new_suite_in_the_gate_is_counted_on_the_trunk_before_it_is_compared(self):
        """Found by the last review: counts of the old gate were held against the new one, step by step."""
        self.proving()
        many = 'import unittest\nclass T(unittest.TestCase):\n' + ''.join(f'    def test_{n}(self):\n        pass\n' for n in 'abc')
        config = json.loads((self.repo / land.CONFIG).read_text(encoding='utf-8'))
        suite = {**config['gate'][0], 'run': [sys.executable, '-m', 'unittest', 'discover', '-s', 'side']}
        self.branch('suite', {'side/test_side.py': many, land.CONFIG: json.dumps({**config, 'gate': [suite, *config['gate']], 'plant': [
            {'files': ['app/*.py', 'side/*.py'], 'run': config['gate'][0]['run']}]})})
        self.assertEqual(self.land('suite'), 0, self.out.getvalue())
        git(self.repo, 'fetch', '-q', 'origin', 'main')
        self.branch('fewer', {'side/test_side.py': many.replace('def test_c', 'def later_c')}, reviewed=False, start='FETCH_HEAD')
        self.refuses('fewer', saying='fewer tests than the trunk: [2, 1] instead of [3, 1]')
        good = self.spec(('18, True', True), ('17, True', False), ('18, False', False))
        self.branch('good', {'app/adult.py': self.ADULT, 'spec/test_adult.py': good}, reviewed=False, start='FETCH_HEAD')
        self.assertEqual(self.land('good'), 0, self.out.getvalue())

    def test_words_like_ignore_in_a_new_test_are_fine(self):
        self.proving()
        good = self.spec(('18, True', True), ('17, True', False), ('18, False', False)) + '        self.assertNotEqual("ignore", "skip")\n'
        self.branch('good', {'app/adult.py': self.ADULT, 'spec/test_adult.py': good}, reviewed=False)
        self.assertEqual(self.land('good'), 0, self.out.getvalue())

    def test_the_first_gate_needs_a_review(self):
        git(self.repo, 'rm', '-q', land.CONFIG)
        self.commit('none')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.branch('gate', {land.CONFIG: json.dumps(self.config())}, reviewed=False)
        self.refuses('gate', saying='brings its own gate', more=['--bootstrap'])
        self.review('gate')
        self.assertEqual(self.land('gate', more=['--bootstrap']), 0, self.out.getvalue())

    def test_a_conflict_goes_back(self):
        self.branch('a', {'src/same': 'one'})
        self.branch('b', {'src/same': 'two'})
        self.assertEqual(self.land('a', 'b'), 1)
        self.assertIn('sent back: b: conflicts with the trunk', self.out.getvalue())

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
                    '{"trunk":"main","gate":[{"run":["x"],"count":"(1)","min":0}]}',
                    '{"trunk":"main","gate":[{"run":["x"],"count":"(1)","min":1,"timeout":"9"}]}'):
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

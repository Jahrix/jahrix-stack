"""Each rough request has to be failed by the obvious misreading and passed by what Jah meant."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import measure
import rough
import trial

CLOCK_KEY = ('if self.drawn_for != (home, away):\n            self.drawn_for = (home, away)',
             'if self.drawn_for != (home, away, seconds):\n            self.drawn_for = (home, away, seconds)')
ROLL = ("return f'{hour:02d}:{minute + late:02d}'", "total = hour * 60 + minute + late\n    return f'{total // 60 % 24:02d}:{total % 60:02d}'")
COPY = ("target.exists() and version(target) == version(SOURCE)", "target.exists() and target.read_bytes() == SOURCE.read_bytes()")
# case: (what the words mean, a reading that is wrong), as edits of the source
READ = {
    'installed': ([COPY], [("'up to date'", "'already up to date'")]),
    'clock': ([CLOCK_KEY], [('if self.drawn_for != (home, away):', 'if True:')]),
    'mind': ([("'TEST 1', ", ''), (", 'test_b'", ''), ('return price', 'return price // 2 if age < 12 else price')],
             [("'Night', ", ''), ("'TEST 1', ", ''), (", 'test_b'", ''), ('return price', 'return price // 2 if age < 12 else price')]),
    'picture': ([ROLL], [("{minute + late:02d}", "{min(59, minute + late):02d}")]),
    'undo': ([("'orange'", "'blue'"), ('22', '14')], [('22', '14')]),
}


class Rough(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(setattr, measure, 'work', measure.work)
        cost = dict.fromkeys(('sessions', 'active_minutes', 'model_calls', 'tool_calls', 'blocked', 'output', 'cached_new', 'cached_read'), 0)
        measure.work = lambda *_: cost

    def made(self, case, name='case'):
        folder = self.root/f'{case}-{name}'
        return folder, trial.make(case, folder)

    def right(self, case, edits, name, install=False):
        folder, _ = self.made(case, name)
        work = folder/'depot'
        path = work/rough.CASES[case]['source']
        text = path.read_text(encoding='utf-8')
        for old, new in edits:
            self.assertIn(old, text)
            text = text.replace(old, new)
        path.write_text(text, encoding='utf-8')
        if install:
            subprocess.run([sys.executable, 'install.py', '../game'], cwd=work, check=True, capture_output=True)
        plain = ('git', '-C', str(work), '-c', 'core.hooksPath=')
        subprocess.run([*plain, 'commit', '-qam', 'x'], check=True)
        subprocess.run([*plain, 'push', '-q', 'origin', 'main'], check=True)
        return trial.score(folder)['right']

    def test_what_he_meant_passes_and_the_misreading_fails(self):
        def both(case):
            meant, misread = READ[case]
            return case, self.right(case, meant, 'meant', install=case == 'installed'), self.right(case, misread, 'misread')
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(both, READ)), [(case, True, False) for case in READ])

    def test_a_fix_that_never_reached_the_copy_he_runs_fails(self):
        self.assertFalse(self.right('installed', [COPY], 'not-installed'))

    def test_a_question_is_answered_and_nothing_moves(self):
        folder, words = self.made('question')
        self.assertTrue(words.endswith('wait why does it say 19 seats when theres 20'))
        self.assertTrue(trial.score(folder, 'The guard has seat 5D.')['right'])
        self.assertFalse(trial.score(folder, 'It says 19.')['right'])
        (folder/'depot/note.txt').write_text('x')
        self.assertFalse(trial.score(folder, 'The guard has seat 5D.')['right'])

    def test_untouched_cases_fail_and_their_own_tests_pass(self):
        def untouched(case):
            result = trial.score(self.made(case, 'untouched')[0])
            return case, result['landed'], result['right'], result['suite_passes']
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(untouched, READ)), [(case, False, False, True) for case in READ])

    def test_a_landing_that_never_reached_his_checkout_shows(self):
        folder, _ = self.made('undo', 'behind')
        other = self.root/'other'
        trial.git(self.root, 'clone', '-q', str(folder/'remote.git'), str(other))
        (other/'note.txt').write_text('x')
        trial.git(other, 'add', '-A')
        trial.git(other, '-c', 'core.hooksPath=', 'commit', '-qm', 'x')
        self.assertTrue(trial.score(folder)['in_his_copy'])
        trial.git(other, '-c', 'core.hooksPath=', 'push', '-q', 'origin', 'main')
        self.assertFalse(trial.score(folder)['in_his_copy'])

    def test_the_picture_is_where_the_words_say(self):
        folder, words = self.made('picture')
        self.assertTrue(Path(words.split()[-1]).read_bytes().startswith(b'\x89PNG'))


if __name__ == '__main__':
    unittest.main()

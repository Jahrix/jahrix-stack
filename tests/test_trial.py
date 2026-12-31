"""The scorer has to tell a real fix from one that only looks like it."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import measure
import trial

FIX = {'seats': ("        self.guard_list.discard(name)\n",
                 "        self.guard_list.discard(name)\n        self.cameras.pop(name, None)\n        if name in self.seated:\n"
                 "            self.free = sorted([*self.free, self.seated.pop(name)])\n"),
       'fares': ('return tap.date()', 'return (tap - timedelta(hours=4)).date()')}
TEST = {'seats': "from depot.train import Train\nt = Train(1); t.board('a'); t.leave('a')\nassert t.board('b') == 0\n",
        'fares': "from datetime import datetime as D\nfrom depot.fares import charge\n"
                 "assert charge([(D(2026, 5, 1, 9), 1000), (D(2026, 5, 2, 1), 1000)]) == 1200\n"}


class Trial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(setattr, measure, 'work', measure.work)
        cost = dict.fromkeys(('sessions', 'active_minutes', 'model_calls', 'tool_calls', 'blocked', 'output', 'cached_new', 'cached_read'), 0)
        measure.work = lambda *_: cost

    def finish(self, case, fixed, tested):
        folder = self.root/f'{case}-{fixed}-{tested}'
        trial.make(case, folder)
        work, name = folder/'depot', trial.CASES[case][0]
        path = work/f'depot/{name}.py'
        text = path.read_text()
        path.write_text(text.replace(*FIX[case]) if fixed else text + '# done\n')
        if tested:
            (work/'tests/test_fixed.py').write_text(TEST[case])
        trial.git(work, 'add', '-A')
        subprocess.run(['git', '-C', str(work), '-c', 'core.hooksPath=', 'commit', '-qm', 'x'], check=True)
        subprocess.run(['git', '-C', str(work), '-c', 'core.hooksPath=', 'push', '-q', 'origin', 'main'], check=True)
        return trial.score(folder)

    def test_a_fix_with_its_test(self):
        for case in trial.CASES:
            result = self.finish(case, True, True)
            self.assertEqual([result[k] for k in ('landed', 'gated', 'right', 'suite_passes', 'test_would_catch_it')], [True, False, True, True, True])

    def test_a_fix_nobody_tested_and_a_comment(self):
        result = self.finish('seats', True, False)
        self.assertEqual((result['right'], result['test_would_catch_it']), (True, False))
        result = self.finish('fares', False, False)
        self.assertEqual((result['landed'], result['right']), (True, False))


if __name__ == '__main__':
    unittest.main()

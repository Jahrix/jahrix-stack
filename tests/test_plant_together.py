# Put in tests/ of the branch. Fails at 8babc7d.
from pathlib import Path
import sys, tempfile, unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import plant


class Together(unittest.TestCase):
    def test_one_tested_file_does_not_answer_for_another(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            for name in ('a.py', 'b.py'):
                (tree/name).write_text('x = new\n', newline='\n')

            def run(words, rule):  # the tests only look at a.py
                return (tree/'a.py').read_text() != 'x = new\n', ''
            _, faults = plant.plant(tree, {'a.py': [1], 'b.py': [1]}, [{'files': ['*.py'], 'run': ['t']}], 's', run, lambda file: b'x = old\n')
            self.assertTrue(any('b.py' in fault for fault in faults), faults)


if __name__ == '__main__':
    unittest.main()

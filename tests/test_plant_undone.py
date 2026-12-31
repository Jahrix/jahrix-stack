from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import plant

OLD = 'def leave(self, name):\n    self.names.discard(name)\n'
NEW = OLD + '    self.free.append(self.seats.pop(name))\n    self.free.sort()\n'


class Undone(unittest.TestCase):
    def ask(self, notices, old=OLD, output='AssertionError'):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'a.py'
            path.write_text(NEW, newline='\n')

            def run(words, rule):
                return notices and path.read_text() == OLD, output
            rule = {'files': ['*.py'], 'run': ['tests'], 'invalid': 'SyntaxError'}
            result = plant.plant(Path(temp), {'a.py': [3, 4]}, [rule], 'seed', run, lambda file: old and old.encode())
            self.assertEqual(path.read_text(), NEW)
            return result

    def test_a_simple_fix_with_its_test(self):
        self.assertEqual(self.ask(True), (1, []))

    def test_the_same_fix_without_one(self):
        caught, faults = self.ask(False)
        self.assertEqual((caught, len(faults)), (0, 1))
        self.assertIn('nothing tests it', faults[0])

    def test_a_new_file_or_one_that_does_not_compile_still_needs_a_reviewer(self):
        for changes in (dict(old=None), dict(output='SyntaxError')):
            self.assertEqual(self.ask(True, **changes), (0, ['a.py: no planted bug can test it']))


if __name__ == '__main__':
    unittest.main()

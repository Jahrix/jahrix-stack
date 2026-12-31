import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plant


class Plant(unittest.TestCase):
    def test_bugs_turn_behaviour_round(self):
        for line, wanted in (('if (a === b && c)', ['if (a !== b && c)', 'if (a === b || c)']), ('return x <= 3', ['return x > 3']), ('if a < b:', ['if a >= b:']),
                             ('if (!ready) stop();', ['if (ready) stop();']), ('if not done and ok:', ['if done and ok:', 'if not done or ok:']), ('x = a + b', ['x = a - b'])):
            with self.subTest(line):
                self.assertEqual(sorted(plant.bugs(line, 'a.ts' if '(' in line or 'return' in line else 'a.py')[0]), sorted(wanted))

    def test_words_comments_and_types_are_not_code(self):
        for line in ("say('a && b')", '// a && b', '# not here', 'import { a } from "b"', 'call(x) // true', 'println!("a == b")', "f(x => x)", 'Vec<u8>', 'a -> b'):
            with self.subTest(line):
                self.assertEqual(plant.bugs(line, 'a.py' if line.startswith('#') else 'a.rs')[0], [])

    def test_files_come_back_and_only_the_first_rule_answers(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            (tree / 'a.py').write_bytes(b'x = a + b\r\ny = \xff + 1\r\n')
            before, seen = (tree / 'a.py').read_bytes(), []

            def run(words, rule):
                seen.append((words[0], (tree / 'a.py').read_bytes() != before))
                return len(seen) == 2, 'does not compile' if len(seen) == 2 else ''
            rules = [{'files': ['*.PY'], 'run': ['first'], 'invalid': 'not compile'}, {'files': ['a*'], 'run': ['second']}]
            caught, missed = plant.plant(tree, {'a.py': [1, 2]}, rules, 'seed', run)
            self.assertEqual((caught, len(missed), seen), (0, 1, [('first', False), ('first', True), ('first', True), ('first', False)]))
            self.assertEqual((tree / 'a.py').read_bytes(), before)

    def test_bugs_of_the_same_size_in_the_same_second_are_told_apart(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            (tree / 'm.py').write_text('def f(a, b):\n    return a >= 18 and b\n')

            def run(words, rule):
                return subprocess.run(words, cwd=tree, capture_output=True).returncode, ''
            rule = {'files': ['m.py'], 'run': [sys.executable, '-c', 'import m; assert m.f(18, True)']}
            for seed in 'abcdef':
                self.assertFalse(run(rule['run'], rule)[0])
                self.assertEqual(plant.plant(tree, {'m.py': [2]}, [rule], seed, run)[0], 1)

    def test_the_same_commit_gets_the_same_questions_from_every_file(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            for name in 'ab':
                (tree / name).write_text('x = a + b\n' * 40)
            lines = {'a': list(range(1, 41)), 'b': list(range(1, 41))}
            first = plant.choose(tree, lines, 'seed', 6)
            self.assertEqual(first, plant.choose(tree, lines, 'seed', 6))
            self.assertEqual([file for file, _, _ in first].count('a'), 3)


if __name__ == '__main__':
    unittest.main()

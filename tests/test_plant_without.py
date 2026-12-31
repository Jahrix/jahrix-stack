from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import plant

LEAVE = '''def leave(self, name):
    seat = self.seated.pop(name)
    self.free.append(
        seat)
    self.free.sort()
    return seat
'''


class Without(unittest.TestCase):
    def chosen(self, name, source):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp)/name).write_text(source, encoding='utf-8', newline='\n')
            return {(at, bug) for _, at, bug in plant.choose(Path(temp), {name: list(range(1, source.count('\n') + 1))}, 'seed', 99)}

    def test_a_plain_fix_loses_one_whole_statement(self):
        self.assertEqual(self.chosen('a.py', LEAVE), {(2, '    pass'), (5, '    pass'), (6, '    pass')})

    def test_a_better_bug_goes_first(self):
        self.assertEqual({at for at, _ in self.chosen('a.py', LEAVE + '    return seat and name\n')}, {7})

    def test_a_statement_in_braces(self):
        source = 'const a = 3n;\nlet b;\nb = f(a);\nthis.free.push(b);\nreturn b;\n}\nfree(\n'
        self.assertEqual(self.chosen('a.ts', source), {(3, ''), (4, '')})

    def test_a_file_of_words_still_has_nothing(self):
        self.assertEqual(self.chosen('a.py', '"""Words\nmore words\n"""\nimport os\n'), set())
        self.assertEqual(self.chosen('a.toml', 'name = "x"\n'), set())


if __name__ == '__main__':
    unittest.main()

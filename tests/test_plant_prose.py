from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import plant

SOURCE = '''"""What it does and why.

  tool.py score FOLDER     the checks and what they cost
"""
LIMIT = 3 + 4
TEXT = LIMIT and """
a and b
more and more"""


def ready(a, b):
    """One line and no more."""
    return a and b
'''


class Prose(unittest.TestCase):
    def lines_asked(self, name, source):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp)/name).write_text(source, encoding='utf-8', newline='\n')
            return {at for _, at, _ in plant.choose(Path(temp), {name: list(range(1, source.count('\n') + 1))}, 'seed', 99)}

    def test_bugs_go_into_code_and_not_into_words(self):
        self.assertEqual(self.lines_asked('a.py', SOURCE), {5, 6, 13})

    def test_a_comment_behind_the_quotes_is_no_code(self):
        self.assertEqual(self.lines_asked('a.py', '"""Example\nwords and more"""  # module documentation\n'), set())

    def test_a_file_that_does_not_parse_is_asked_everywhere(self):
        self.assertIn(7, self.lines_asked('a.py', SOURCE + 'x = (\n'))

    def test_other_languages_keep_their_lines(self):
        self.assertIn(1, self.lines_asked('a.ts', 'const a = b && c\n'))


if __name__ == '__main__':
    unittest.main()

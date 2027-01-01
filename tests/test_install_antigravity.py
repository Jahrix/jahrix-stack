"""Antigravity finds the skills in ~/.agents but reads its rules only from ~/.gemini, so Gemini wrote right code and never landed it."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from install import Install


class Antigravity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home/'.agents').mkdir()
        (self.home/'.agents/RULES.md').write_text('# Rules é\n', encoding='utf-8')

    def test_gemini_gets_the_rules_with_and_without_claude(self):
        (self.home/'.gemini').mkdir()
        (self.home/'.gemini/GEMINI.md').write_text('his')
        for claude in (False, True):
            with self.subTest(claude=claude):
                if claude:
                    (self.home/'.claude').mkdir()
                    (self.home/'.gemini/AGENTS.md').unlink()
                Install(self.home).run()
                self.assertTrue((self.home/'.gemini/AGENTS.md').read_text(encoding='utf-8').endswith('# Rules é\n'))
                self.assertTrue((self.home/'.agents/skills/intent-first/SKILL.md').is_file())
                self.assertEqual((self.home/'.gemini/GEMINI.md').read_text(), 'his')
                self.assertEqual(Install(self.home).run()['changed'], [])

    def test_nothing_is_made_for_an_agent_that_is_not_there(self):
        with self.assertRaises(SystemExit):
            Install(self.home).run()
        (self.home/'.claude').mkdir()
        Install(self.home).run()
        self.assertFalse((self.home/'.gemini').exists() or (self.home/'.codex').exists())


if __name__ == '__main__':
    unittest.main()

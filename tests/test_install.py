import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from install import Install


class Installed(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(suffix=' with space')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for name in ('.claude/skills/duo-loop', '.claude/skills/mine', '.codex', '.agents/hooks',
                     '.local/share/jahrix-stack/intent-first/skills/intent-first/scripts'):
            (self.home/name).mkdir(parents=True)
        self.put('.claude/skills/duo-loop/SKILL.md', 'old')
        self.put('.claude/skills/mine/SKILL.md', 'mine')
        self.put('.agents/RULES.md', '# Rules é\n')
        self.put('.agents/hooks/test-guard.sh', 'exit 2')
        self.put('.agents/hooks/call-budget.sh', 'exit 2')
        self.hook = '.local/share/jahrix-stack/intent-first/skills/intent-first/scripts/hook.py'
        self.put(self.hook, 'print("old advice")')
        dead = {'hooks': [{'type': 'command', 'command': 'python "x/intent-first/scripts/hook.py"'}]}
        mine = {'hooks': [{'type': 'command', 'command': 'mine'}]}
        self.put('.claude/settings.json', '\ufeff' + json.dumps({'model': 'x', 'hooks': {
            'Stop': [dead, mine], 'UserPromptSubmit': [dead],
            'PreToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'sh ~/.agents/hooks/bash-gate.sh'}]}]}}))
        self.put('.codex/hooks.json', json.dumps({'hooks': {'Stop': [dead]}}))
        self.mine = mine

    def put(self, name, text):
        (self.home/name).write_text(text, encoding='utf-8')

    def read(self, name):
        return (self.home/name).read_text(encoding='utf-8')

    def test_replaces_the_old_and_keeps_what_is_not_ours(self):
        result = Install(self.home).run()
        settings = json.loads(self.read('.claude/settings.json'))
        self.assertEqual((settings['model'], settings['hooks']['Stop'], 'UserPromptSubmit' in settings['hooks']), ('x', [self.mine], False))
        self.assertEqual(settings['hooks']['PreToolUse'][0]['matcher'], 'Bash|PowerShell')
        self.assertEqual(json.loads(self.read('.codex/hooks.json')), {'hooks': {}})
        self.assertEqual(self.read('.claude/skills/mine/SKILL.md'), 'mine')
        self.assertFalse((self.home/'.claude/skills/duo-loop').exists())
        self.assertEqual((Path(result['backup'])/'.claude/skills/duo-loop/SKILL.md').read_text(), 'old')
        self.assertEqual((Path(result['backup'])/'.agents/hooks/test-guard.sh').read_text(), 'exit 2')
        for name in ('.agents/skills/ship/SKILL.md', '.claude/skills/ship/SKILL.md', '.agents/git-hooks/pre-push',
                     '.local/share/jahrix-stack/intent-first/tools/land.py'):
            self.assertTrue((self.home/name).is_file(), name)
        self.assertTrue(self.read('.codex/AGENTS.md').endswith('# Rules é\n'))

    def test_a_second_run_changes_nothing(self):
        Install(self.home).run()
        self.assertEqual(Install(self.home).run(), {'changed': [], 'backup': None})

    def test_a_session_that_is_still_open_is_not_blocked(self):
        Install(self.home).run()
        done = subprocess.run([sys.executable, '-I', str(self.home/self.hook)], input='{}', capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ''))
        self.assertIn('exit 0', self.read('.agents/hooks/test-guard.sh'))

    def test_without_an_agent_it_touches_nothing(self):
        with tempfile.TemporaryDirectory() as empty, self.assertRaises(SystemExit):
            Install(Path(empty)).run()


class Skills(unittest.TestCase):
    """Skill text is loaded into every session that uses it, so it has a budget, and it may not name what is not here."""
    def test_short_and_real(self):
        for path in (ROOT/'skills').glob('*/SKILL.md'):
            text = path.read_text(encoding='utf-8')
            self.assertTrue(text.startswith(f'---\nname: {path.parent.name}\ndescription: '), path)
            self.assertLess(len(text), 6600 if path.parent.name == 'megacook' else 2600, path)
            for gone in ('outcome.py', 'duo-loop', 'verify-pr', 'nine-judge', 'babysit-pr'):
                self.assertNotIn(gone, text, path)


if __name__ == '__main__':
    unittest.main()

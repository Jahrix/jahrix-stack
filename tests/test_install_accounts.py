"""Each Claude account on this PC has a folder of its own, and the one Jah works in was called .claude_proxy."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from install import Install


class Accounts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        gate = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'sh ~/.agents/hooks/bash-gate.sh'}]}
        dead = {'hooks': [{'type': 'command', 'command': 'sh ~/.agents/hooks/verify-stop.sh'}]}
        for name in ('.claude', '.claude_proxy', '.claude_second'):
            (self.home/name/'skills/nine-judge').mkdir(parents=True)
            (self.home/name/'settings.json').write_text(json.dumps({'hooks': {'PreToolUse': [gate], 'Stop': [dead]}}))
            (self.home/name/'CLAUDE.md').write_text('his')
        (self.home/'.claude-backup').mkdir()  # not an account: nothing was ever set up in it
        (self.home/'.claude.json').write_text('{}')

    def test_every_account_gets_the_same_stack(self):
        Install(self.home).run()
        for name in ('.claude', '.claude_proxy', '.claude_second'):
            with self.subTest(name):
                root = self.home/name
                self.assertTrue((root/'skills/intent-first/SKILL.md').is_file())
                self.assertFalse((root/'skills/nine-judge').exists())
                hooks = json.loads((root/'settings.json').read_text())['hooks']
                self.assertEqual([group['matcher'] for group in hooks.pop('PreToolUse')], ['Bash|PowerShell'])
                self.assertEqual(hooks, {})
                self.assertEqual((root/'CLAUDE.md').read_text(), 'his')
        self.assertEqual(list((self.home/'.claude-backup').iterdir()), [])
        self.assertEqual(Install(self.home).run()['changed'], [])


if __name__ == '__main__':
    unittest.main()

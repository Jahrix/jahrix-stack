import json
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest

install = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/install_windows.py'))['install']


class WindowsInstall(unittest.TestCase):
    def test_keeps_existing_config_and_is_repeatable(self):
        with tempfile.TemporaryDirectory(suffix=' with space') as d:
            home = Path(d)
            (home/'.claude/skills/council').mkdir(parents=True)
            (home/'.codex').mkdir()
            (home/'.claude/skills/council/SKILL.md').write_text('old council')
            mine = {'matcher': '', 'hooks': [{'type': 'command', 'command': 'mine'}]}
            settings = home/'.claude/settings.json'
            settings.write_text(json.dumps({'model': 'x', 'hooks': {'Stop': [mine]}}), encoding='utf-8-sig')
            result = install(home)
            once = settings.read_bytes()
            install(home)
            self.assertEqual(settings.read_bytes(), once)
            data = json.loads(once)
            self.assertEqual((data['model'], data['hooks']['Stop'][0], len(data['hooks']['Stop'])), ('x', mine, 2))
            self.assertEqual((Path(result['backup'])/'.claude/skills/council/SKILL.md').read_text(), 'old council')
            self.assertTrue((home/'.agents/skills/intent-first/SKILL.md').is_file())
            self.assertFalse((home/'.claude/skills/full-send').exists())
            command = json.loads((home/'.codex/hooks.json').read_text())['hooks']['UserPromptSubmit'][0]['hooks'][0]['command']
            out = subprocess.run(shlex.split(command), capture_output=True, text=True, check=True, input=json.dumps(
                dict(hook_event_name='UserPromptSubmit', session_id='s', cwd=d, prompt='Fix the clipped mobile page')))
            self.assertIn('intent-first', out.stdout)

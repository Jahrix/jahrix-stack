from pathlib import Path
import json
import runpy
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
audit=runpy.run_path(str(ROOT/'tools/audit.py'))['audit']


class Config(unittest.TestCase):
    def test_approval_regression(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            root=home/'.codex'
            root.mkdir()
            cfg=root/'AGENTS.md'
            baseline='- Before any job likely to take more than an hour or many builds, tell me the rough cost in hours and get a yes.'
            policy='intent-first extra costs destructive credential publication merges'
            cfg.write_text(policy+'\n'+baseline)
            self.assertTrue(any('routine approval' in error for error in audit(home)))
            cfg.write_text(policy)
            self.assertFalse(audit(home))
            cfg.write_text(policy.replace('publication',''))
            self.assertTrue(audit(home))

    def test_duplicate_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            root=home/'.codex'
            root.mkdir()
            item=dict(hooks=[dict(command='python3 -I intent-first/scripts/hook.py')])
            cfg=root/'hooks.json'
            cfg.write_text(json.dumps(dict(hooks=dict(UserPromptSubmit=[item],Stop=[item,item]))))
            self.assertEqual(len(audit(home)),1)

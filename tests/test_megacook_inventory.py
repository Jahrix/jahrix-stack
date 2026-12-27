import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/megacook/scripts'
sys.path.insert(0, str(SCRIPTS))
import inventory


class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'repo with space'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        (self.repo / 'src').write_text('before')
        self.git('add', 'src')
        self.git('commit', '-qm', 'baseline')
        self.git('remote', 'add', 'origin', 'https://tester:do-not-store@github.com/Example/Demo.git')
        self.wt = self.root / 'second'
        self.git('worktree', 'add', '-q', '-b', 'testing', str(self.wt))

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args])

    def test_unique_paths_shared_identity_and_no_content_or_credentials(self):
        (self.repo / 'src').write_text('do-not-store')
        (self.wt / 'private-name').write_text('do-not-store')
        original = (self.repo / '.git/index').read_bytes()
        rows = inventory.scan([self.repo, self.wt, self.repo / '.'], 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual({x['project'] for x in rows}, {'github.com/example/demo'})
        self.assertEqual({x['branch'] for x in rows}, {'main', 'testing'})
        self.assertEqual(sum(x['tracked'] for x in rows), 1)
        self.assertEqual(sum(x['untracked'] for x in rows), 1)
        self.assertNotIn('do-not-store', json.dumps(rows))
        self.assertNotIn('private-name', json.dumps(rows))
        self.assertEqual((self.repo / '.git/index').read_bytes(), original)

    def test_detached_dirty_and_broken_roots_remain_distinct(self):
        self.git('checkout', '--detach', '-q')
        (self.repo / 'src').write_text('after')
        self.git('add', 'src')
        broken = self.root / 'orphan'
        broken.mkdir()
        (broken / '.git').write_text('gitdir: missing\n')
        rows = inventory.scan([broken, self.repo, self.repo / 'missing', self.repo / 'sub'], 1)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum('error' in x for x in rows), 3)
        good, = [x for x in rows if 'error' not in x]
        self.assertEqual((good['branch'], good['tracked']), ('(detached)', 1))
        self.assertEqual(good['head'], self.git('rev-parse', 'HEAD').decode().strip())

    def test_normalize_protocols_and_keep_unrelated_remotes_separate(self):
        self.assertEqual(inventory.canonical('git@github.com:EXAMPLE/Demo.git'), 'github.com/example/demo')
        self.assertEqual(inventory.canonical('ssh://git@github.com/Example/demo.git'), 'github.com/example/demo')
        self.assertNotEqual(inventory.canonical('https://git.example.com/ns/a'), inventory.canonical('https://git.example.com/ns/b'))
        self.assertIsNone(inventory.canonical('file:///home/user/private/data'))
        self.assertIsNone(inventory.canonical('C:/work/demo.git'))

    def test_tracked_only_never_reports_unknown_dirt_as_clean(self):
        (self.repo / 'extra').write_text('test')
        row, = inventory.scan([self.repo], 1, tracked_only=True)
        self.assertIsNone(row['untracked'])
        self.assertEqual(row['tracked'], 0)

"""What no build makes again stays, and the cleanup also runs for a session that starts outside a repository."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

import test_disk


class Evidence(test_disk.DiskPrune):
    def test_worlds_evidence_and_databases_in_build_output_stay(self):
        for n, file in enumerate(('run/world/level.dat', 'evidence/after.txt', 'Screenshots/one.png', 'debug/notes.db', 'debug/his.patch')):
            with self.subTest(file):
                repo = self.init_repo(f'kept{n}')
                target = self.make_cargo_target(repo)
                (target / file).parent.mkdir(parents=True, exist_ok=True)
                (target / file).write_text('x', encoding='utf-8')
                test_disk.age_tree(target, 100)
                test_disk.disk.execute(test_disk.disk.plan([repo]), apply=True)
                self.assertTrue((target / file).is_file())

    def test_the_world_the_game_tests_make_goes(self):
        repo = self.init_repo('mod', 'build/\n')
        (repo / 'build.gradle').write_text('', encoding='utf-8')
        world = repo / 'build/run/gameTest/world/level.dat'
        world.parent.mkdir(parents=True)
        world.write_text('x', encoding='utf-8')
        test_disk.age_tree(repo / 'build', 100)
        test_disk.disk.execute(test_disk.disk.plan([repo]), apply=True)
        self.assertFalse((repo / 'build').exists())


class SessionStart(unittest.TestCase):
    @unittest.skipUnless(shutil.which('sh'), 'needs sh')
    def test_cleanup_starts_outside_a_repository(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            tool = Path(home) / '.local/share/jahrix-stack/intent-first/tools/disk.py'
            tool.parent.mkdir(parents=True)
            tool.write_text('import pathlib, sys\n(pathlib.Path(__file__).parent / "ran").write_text(" ".join(sys.argv[1:]))\n', encoding='utf-8')
            hook = Path(__file__).resolve().parents[1] / 'guards/shell/session-start.sh'
            env = {**os.environ, 'HOME': home, 'GIT_CEILING_DIRECTORIES': str(Path(home).parent)}
            subprocess.run(['sh', str(hook)], cwd=home, env=env, check=True, capture_output=True)
            end = time.time() + 20
            while not (tool.parent / 'ran').exists() and time.time() < end:
                time.sleep(0.1)
            time.sleep(0.2)
            self.assertEqual((tool.parent / 'ran').read_text(encoding='utf-8'), '--auto')


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([Evidence('test_worlds_evidence_and_databases_in_build_output_stay'),
                               Evidence('test_the_world_the_game_tests_make_goes'),
                               SessionStart('test_cleanup_starts_outside_a_repository')])


if __name__ == '__main__':
    unittest.main()

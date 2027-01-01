"""Tests for tools/disk.py: real Git repos and temp folders only, finishing in seconds."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import disk


def age_tree(root, hours):
    old = time.time() - hours * 3600
    for cur, dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(cur, name)
            if not disk.is_link(Path(p)):
                os.utime(p, (old, old))
    for cur, dirs, _ in os.walk(root, topdown=False):
        if not disk.is_link(Path(cur)):
            os.utime(cur, (old, old))


def make_junction(link, target):
    if os.name == 'nt':
        subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)
    else:
        os.symlink(target, link, target_is_directory=True)


class DiskPrune(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {**os.environ, 'GIT_CONFIG_GLOBAL': str(self.root / 'gitconfig'), 'GIT_CONFIG_NOSYSTEM': '1'}
        (self.root / 'gitconfig').write_text('[user]\nname=t\nemail=t@example.invalid\n[init]\ndefaultBranch=main\n', encoding='utf-8')

    def init_repo(self, name, gitignore='target/\n'):
        repo = self.root / name
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', '-C', str(repo), 'init', '-q'], env=self.env, check=True)
        if gitignore is not None:
            (repo / '.gitignore').write_text(gitignore, encoding='utf-8')
        (repo / 'README.md').write_text('hi\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(repo), 'add', '-A'], env=self.env, check=True)
        subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'init'], env=self.env, check=True)
        return repo

    def make_cargo_target(self, repo, age_hours=72, size=4096):
        target = repo / 'target'
        (target / 'debug').mkdir(parents=True, exist_ok=True)
        (target / 'CACHEDIR.TAG').write_text('Signature: 8a477f597d28d172789f06886806bc55\n', encoding='utf-8')
        (target / 'debug' / 'app.bin').write_bytes(b'x' * size)
        age_tree(target, age_hours)
        return target

    def test_removes_old_ignored_target_only_with_apply(self):
        repo = self.init_repo('old-cargo')
        target = self.make_cargo_target(repo, age_hours=72)
        dry = disk.plan([self.root], age_hours=48)
        self.assertEqual([Path(i['path']) for i in dry['remove']], [target])
        disk.execute(dry, apply=False)
        self.assertTrue(target.exists())
        disk.execute(dry, apply=True)
        self.assertFalse(target.exists())

    def test_keeps_dirty_file(self):
        repo = self.init_repo('dirty-repo')
        target = self.make_cargo_target(repo, age_hours=72)
        tracked = target / 'keep.txt'
        tracked.write_text('original\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(repo), 'add', '-f', 'target/keep.txt'], env=self.env, check=True)
        subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'track file in target'], env=self.env, check=True)
        tracked.write_text('dirty uncommitted edit\n', encoding='utf-8')
        age_tree(target, 72)
        planned = disk.plan([self.root], age_hours=1)
        disk.execute(planned, apply=True)
        self.assertTrue(tracked.exists())
        self.assertEqual(tracked.read_text(encoding='utf-8'), 'dirty uncommitted edit\n')

    def test_keeps_unignored_file(self):
        repo_no_ignore = self.init_repo('no-ignore', gitignore='')
        t1 = self.make_cargo_target(repo_no_ignore, age_hours=72)
        repo_negated = self.init_repo('negated-ignore', gitignore='target/*\n!target/important.txt\n')
        t2 = self.make_cargo_target(repo_negated, age_hours=72)
        imp = t2 / 'important.txt'
        imp.write_text('hand-written\n', encoding='utf-8')
        age_tree(t2, 72)
        planned = disk.plan([self.root], age_hours=1)
        disk.execute(planned, apply=True)
        self.assertTrue((t1 / 'debug' / 'app.bin').exists())
        self.assertTrue(imp.exists())

    def test_keeps_junction_target(self):
        precious = self.root / 'precious'
        precious.mkdir()
        gold = precious / 'savegame.dat'
        gold.write_text('do not delete\n', encoding='utf-8')
        repo1 = self.init_repo('junc-inside')
        t1 = self.make_cargo_target(repo1, age_hours=72)
        make_junction(t1 / 'link', precious)
        age_tree(t1, 72)
        repo2 = self.init_repo('junc-self')
        make_junction(repo2 / 'target', precious)
        planned = disk.plan([self.root], age_hours=1)
        disk.execute(planned, apply=True)
        self.assertTrue(gold.exists())
        self.assertEqual(gold.read_text(encoding='utf-8'), 'do not delete\n')

    def test_keeps_folder_in_use(self):
        repo = self.init_repo('in-use')
        target = self.make_cargo_target(repo, age_hours=72)
        holder = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], cwd=str(target))
        self.addCleanup(lambda: (holder.terminate(), holder.wait()))
        time.sleep(0.25)
        planned = disk.plan([self.root], age_hours=1)
        disk.execute(planned, apply=True)
        self.assertTrue((target / 'debug' / 'app.bin').exists())
        self.assertTrue(any(Path(k['path']) == target and k['reason'] == 'in use' for k in planned['keep']))

    def test_keeps_installer(self):
        r_exe = self.init_repo('inst-exe', gitignore='target/\n')
        t_exe = self.make_cargo_target(r_exe, age_hours=72)
        setup_exe = t_exe / 'release' / 'App-Setup-1.0.exe'
        setup_exe.parent.mkdir(parents=True, exist_ok=True)
        setup_exe.write_bytes(b'MZ')
        age_tree(t_exe, 72)

        r_msi = self.init_repo('inst-msi', gitignore='artifacts/\n')
        (r_msi / 'App.csproj').write_text('<Project/>', encoding='utf-8')
        msi = r_msi / 'artifacts' / 'App.msi'
        msi.parent.mkdir(parents=True, exist_ok=True)
        msi.write_bytes(b'MSI')
        age_tree(r_msi / 'artifacts', 72)

        r_jar = self.init_repo('inst-jar', gitignore='build/\n')
        (r_jar / 'build.gradle').write_text('// gradle', encoding='utf-8')
        jar = r_jar / 'build' / 'libs' / 'app-1.0.jar'
        jar.parent.mkdir(parents=True, exist_ok=True)
        jar.write_bytes(b'PK')
        age_tree(r_jar / 'build', 72)

        planned = disk.plan([self.root], age_hours=1)
        disk.execute(planned, apply=True)
        self.assertTrue(setup_exe.exists())
        self.assertTrue(msi.exists())
        self.assertTrue(jar.exists())

    def test_size_cap_prunes_oldest_first(self):
        r_old = self.init_repo('cap-old')
        t_old = self.make_cargo_target(r_old, age_hours=5, size=2 * 1024 * 1024)
        r_new = self.init_repo('cap-new')
        t_new = self.make_cargo_target(r_new, age_hours=2, size=2 * 1024 * 1024)
        planned = disk.plan([self.root], age_hours=48, max_gb=0.0025, grace_minutes=30)
        disk.execute(planned, apply=True)
        self.assertFalse(t_old.exists())
        self.assertTrue(t_new.exists())

    def session(self):
        """What an old agent session leaves in the temp folder: a script somebody wrote, and a Cargo target."""
        pad = self.root/'temp/claude/0123/uuid/scratchpad'
        target = pad/'probe-target'
        (target/'debug').mkdir(parents=True)
        for file in (pad/'probe.py', target/'CACHEDIR.TAG', target/'.rustc_info.json', target/'debug/a.rlib'):
            file.write_text('x')
        old = time.time() - 30 * 86400
        for path in (*pad.rglob('*'), pad):
            os.utime(path, (old, old))
        return pad, target

    def test_an_old_session_loses_its_build_output_and_nothing_else(self):
        pad, target = self.session()
        disk.execute(disk.plan([], temp_dir=self.root/'temp'), apply=True)
        self.assertFalse(target.exists())
        self.assertEqual((pad/'probe.py').read_text(), 'x')

    def test_a_build_from_this_morning_survives_the_size_cap(self):
        _, target = self.session()
        recent = time.time() - 6 * 3600
        for path in (*target.rglob('*'), target):
            os.utime(path, (recent, recent))
        planned = disk.plan([], temp_dir=self.root/'temp', max_gb=0)
        self.assertEqual(planned['remove'], [])

    def pruned(self, repo, folder, age_hours=900):
        age_tree(repo/folder, age_hours)
        disk.execute(disk.plan([self.root], max_gb=0), apply=True)
        return not (repo/folder).exists()

    def test_a_repository_inside_build_output_stays(self):
        repo = self.init_repo('outer')
        target = self.make_cargo_target(repo)
        (target/'debug/clone/.git').mkdir(parents=True)
        (target/'debug/clone/work.py').write_text('x')
        self.assertFalse(self.pruned(repo, 'target'))

    def test_a_world_called_build_and_folders_with_common_names_stay(self):
        repo = self.init_repo('game', 'run/\nbin/\nartifacts/\nnode_modules/\n')
        for file in ('build.gradle', 'App.csproj', 'package.json'):
            (repo/file).write_text('x')
        for folder in ('run/saves/Build', 'run/saves/build', 'bin', 'artifacts', 'node_modules'):
            (repo/folder).mkdir(parents=True, exist_ok=True)
            (repo/folder/'level.dat').write_text('x')
            with self.subTest(folder):
                self.assertFalse(self.pruned(repo, folder))

    def test_gradle_and_dotnet_output_goes(self):
        repo = self.init_repo('both', 'build/\nobj/\n')
        for file in ('build.gradle', 'App.csproj'):
            (repo/file).write_text('x')
        (repo/'build/classes').mkdir(parents=True)
        (repo/'build/classes/A.class').write_text('x')
        (repo/'obj').mkdir()
        (repo/'obj/project.assets.json').write_text('{}')
        for folder in ('build', 'obj'):
            with self.subTest(folder):
                self.assertTrue(self.pruned(repo, folder))

    def test_a_build_that_starts_after_the_look_keeps_its_files(self):
        repo = self.init_repo('race')
        target = self.make_cargo_target(repo)
        planned = disk.plan([self.root])
        self.assertEqual(len(planned['remove']), 1)
        (target/'debug/new.rlib').write_text('new')
        disk.execute(planned, apply=True)
        self.assertEqual((target/'debug/new.rlib').read_text(), 'new')
        self.assertTrue((target/'debug/app.bin').exists())

    def test_the_log_names_what_went(self):
        repo = self.init_repo('logged')
        target = self.make_cargo_target(repo)
        old, disk.STATE_DIR = disk.STATE_DIR, self.root/'state'
        self.addCleanup(setattr, disk, 'STATE_DIR', old)
        (self.root/'temp').mkdir()
        self.assertEqual(disk.main([str(repo.parent), '--temp', str(self.root/'temp'), '--auto']), 0)
        self.assertFalse(target.exists())
        self.assertIn(str(target), (self.root/'state/disk-prune.log').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

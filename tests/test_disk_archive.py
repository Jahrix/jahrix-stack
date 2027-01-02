"""20 GB of landed build output stayed on 2 January 2027 because of two installers that lay in the archive as well."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import test_disk

disk = test_disk.disk


class Archived(test_disk.DiskPrune):
    def built(self, name, content=b'setup one'):
        repo = self.init_repo(name)
        target = self.make_cargo_target(repo)
        setup = target / 'release/bundle/App_1.0_x64-setup.exe'
        setup.parent.mkdir(parents=True, exist_ok=True)
        setup.write_bytes(content)
        test_disk.age_tree(target, 100)
        return repo, target

    def setUp(self):
        super().setUp()
        # These tests live in TEMP, where nothing counts as kept.
        elsewhere = mock.patch.object(disk.tempfile, 'gettempdir', return_value=str(Path(tempfile.gettempdir()) / 'some other temp'))
        elsewhere.start()
        self.addCleanup(elsewhere.stop)

    def clean(self, repo, *folders):
        with mock.patch.object(disk, 'ARCHIVES_FILE', repo / 'no such list'):
            disk.execute(disk.plan([repo], archive=disk.Archive(disk.archives([str(folder) for folder in folders]))), apply=True)

    def archive(self, repo, content):
        folder = repo.parent / f'{repo.name}-ready'
        folder.mkdir()
        (folder / 'App-1.0-setup.exe').write_bytes(content)
        return folder

    def test_goes_when_the_same_installer_is_archived(self):
        repo, target = self.built('same')
        self.clean(repo, self.archive(repo, b'setup one'))
        self.assertFalse(target.exists())

    def test_stays_when_the_archive_has_another_one_or_none(self):
        repo, target = self.built('other')
        self.clean(repo, self.archive(repo, b'setup two'))
        self.assertTrue(target.exists())
        self.clean(repo)
        self.assertTrue(target.exists())
        self.clean(repo, repo.parent / 'not there')
        self.assertTrue(target.exists())

    def test_a_copy_inside_the_folder_itself_is_no_archive(self):
        repo, target = self.built('inside')
        folder = target / 'ready'
        folder.mkdir()
        (folder / 'copy-setup.exe').write_bytes(b'setup one')
        test_disk.age_tree(target, 100)
        self.clean(repo, folder)
        self.assertTrue(target.exists())

    def test_evidence_still_keeps_the_folder(self):
        repo, target = self.built('evidence')
        (target / 'evidence').mkdir()
        (target / 'evidence/a.txt').write_text('x', encoding='utf-8')
        test_disk.age_tree(target, 100)
        self.clean(repo, self.archive(repo, b'setup one'))
        self.assertTrue(target.exists())

    def test_the_list_of_archives_is_read_and_folders_that_are_gone_are_left_out(self):
        repo, _ = self.built('listed')
        folder, listed = self.archive(repo, b'setup one'), repo.parent / 'archives.txt'
        listed.write_text(f'{folder}\n\n{repo.parent / "gone"}\n', encoding='utf-8')
        with mock.patch.object(disk, 'ARCHIVES_FILE', listed):
            self.assertEqual(disk.archives(), [str(folder)])

    def test_two_builds_are_no_archive_for_each_other(self):
        (one, first), (two, second) = self.built('one'), self.built('two')
        with mock.patch.object(disk, 'ARCHIVES_FILE', one / 'no such list'):
            disk.execute(disk.plan([one, two], archive=disk.Archive([str(one.parent)])), apply=True)
        self.assertTrue(first.exists() and second.exists())

    def test_twins_in_one_build_are_no_archive_for_each_other(self):
        repo, target = self.built('twins')
        (target / 'debug').mkdir(exist_ok=True)
        (target / 'debug/App-setup.exe').write_bytes(b'setup one')
        test_disk.age_tree(target, 100)
        self.clean(repo, repo.parent)
        self.assertTrue(target.exists())

    def test_an_archive_in_another_build_is_none(self):
        (one, first), (two, second) = self.built('left'), self.built('right', b'another')
        folder = second / 'ready'
        folder.mkdir()
        shutil.copy(next(first.rglob('*setup.exe')), folder / 'App-setup.exe')
        test_disk.age_tree(second, 100)
        disk.execute(disk.plan([one, two], archive=disk.Archive([str(folder)])), apply=True)
        self.assertTrue(first.exists())

    @unittest.skipUnless(os.name == 'nt', 'junctions')
    def test_a_junction_back_to_the_build_is_no_archive(self):
        repo, target = self.built('circle')
        link = repo.parent / 'looks like an archive'
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target / 'release')], check=True, capture_output=True)
        self.addCleanup(lambda: os.path.lexists(link) and os.rmdir(link))
        self.clean(repo, link)
        self.assertTrue(target.exists())

    def test_a_copy_that_goes_between_the_scan_and_the_deletion_counts_no_more(self):
        for change in (lambda file: file.unlink(), lambda file: file.write_bytes(b'setup 1ne')):
            name = f'late{change.__code__.co_firstlineno}{id(change)}'
            repo, target = self.built(name)
            folder = self.archive(repo, b'setup one')
            planned = disk.plan([repo], archive=disk.Archive([str(folder)]))
            self.assertEqual(len(planned['remove']), 1)
            change(folder / 'App-1.0-setup.exe')
            disk.execute(planned, apply=True)
            self.assertTrue(target.exists())

    def test_an_empty_installer_has_no_copy(self):
        repo, target = self.built('empty', b'')
        self.clean(repo, self.archive(repo, b''))
        self.assertTrue(target.exists())

    def test_nothing_in_temp_is_an_archive(self):
        repo, target = self.built('temp')
        folder = self.archive(repo, b'setup one')
        with mock.patch.object(disk.tempfile, 'gettempdir', return_value=str(repo.parent)):
            self.clean(repo, folder)
        self.assertTrue(target.exists())

    def test_a_leftover_of_a_run_that_was_cut_off_is_looked_at_again(self):
        repo, target = self.built('cutoff')
        folder, left = self.archive(repo, b'setup one'), target.with_name(target.name + disk.ASIDE)
        target.rename(left)
        (repo / '.gitignore').write_text(f'target/\ntarget{disk.ASIDE}/\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(repo), 'commit', '-qam', 'ignore'], check=True, capture_output=True)
        planned = disk.plan([repo], archive=disk.Archive([str(folder)]))
        self.assertEqual([item['kind'] for item in planned['remove']], ['leftover'])
        (folder / 'App-1.0-setup.exe').unlink()
        disk.execute(planned, apply=True)
        self.assertTrue(left.exists())

    def test_nothing_in_the_temp_folder_that_was_named_is_an_archive(self):
        repo, target = self.built('named')
        folder = self.archive(repo, b'setup one')
        for temps, stays in (([repo.parent], True), ([repo.parent / 'elsewhere'], False)):
            disk.execute(disk.plan([repo], archive=disk.Archive([str(folder)], temps)), apply=True)
            self.assertEqual(target.exists(), stays)

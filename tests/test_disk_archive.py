"""20 GB of landed build output stayed on 2 January 2027 because of two installers that lay in the archive as well."""
import os
import time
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


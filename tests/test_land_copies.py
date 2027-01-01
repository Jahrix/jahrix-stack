"""What landed has to be what he runs. A copy that stays behind is how a fix comes back as "still the old one"."""
import unittest

import test_land as fixture

git = fixture.git


class Copies(unittest.TestCase):
    setUp = fixture.Land.setUp
    config = fixture.Land.config
    write = fixture.Land.write
    commit = fixture.Land.commit
    branch = fixture.Land.branch
    review = fixture.Land.review
    call = fixture.Land.call
    land = fixture.Land.land
    trunk = fixture.Land.trunk

    def head(self):
        return git(self.repo, 'rev-parse', 'HEAD')

    def test_his_clean_checkout_has_the_landed_code(self):
        self.branch('topic', {'src/new': 'fine'})
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual((self.head(), (self.repo/'src/new').read_text()), (self.trunk(), 'fine'))
        self.assertIn('up to date: ', self.out.getvalue())

    def test_unfinished_work_stays_and_the_old_copy_is_named(self):
        self.branch('topic', {'src/new': 'fine'})
        before = self.head()
        self.write('src/base', 'half done')
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual((self.head(), (self.repo/'src/base').read_text()), (before, 'half done'))
        self.assertIn('STILL THE OLD CODE: ', self.out.getvalue())

    def test_an_untracked_file_in_the_way_is_not_overwritten(self):
        self.branch('topic', {'src/new': 'fine'})
        self.write('src/new', 'his own')
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual((self.repo/'src/new').read_text(), 'his own')
        self.assertIn('STILL THE OLD CODE: ', self.out.getvalue())

    def test_his_ignored_settings_are_not_overwritten(self):
        self.write('.gitignore', 'src/settings\n')
        self.commit('ignore')
        git(self.repo, 'push', '-q', 'origin', 'main')
        git(self.repo, 'checkout', '-q', '-b', 'topic')
        self.write('src/settings', 'shipped')
        git(self.repo, 'add', '-f', 'src/settings')
        git(self.repo, 'commit', '-qm', 'topic')
        git(self.repo, 'checkout', '-q', 'main')
        self.write('src/settings', 'his own')
        self.review('topic')
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual((self.repo/'src/settings').read_text(), 'his own')
        self.assertIn('STILL THE OLD CODE: ', self.out.getvalue())

    def test_his_own_commits_on_the_trunk_are_kept(self):
        self.branch('topic', {'src/new': 'fine'})
        self.write('src/mine', 'fine')
        self.commit('mine')
        mine = self.head()
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual(self.head(), mine)
        self.assertIn('STILL THE OLD CODE: ', self.out.getvalue())

    def test_another_branch_and_a_rehearsal_move_nothing(self):
        self.branch('topic', {'src/new': 'fine'})
        before = self.head()
        self.assertEqual(self.land('topic', push=False), 0)
        self.assertEqual(self.head(), before)
        git(self.repo, 'checkout', '-q', '-b', 'other')
        self.assertEqual(self.land('topic'), 0)
        self.assertEqual(self.head(), before)
        self.assertNotIn('OLD CODE', self.out.getvalue())

    def test_a_second_worktree_on_the_trunk_follows(self):
        git(self.repo, 'checkout', '-q', '-b', 'other')
        second = self.root/'second'
        git(self.repo, 'worktree', 'add', '-q', str(second), 'main')
        git(self.repo, 'checkout', '-q', '-b', 'topic')
        self.write('src/new', 'fine')
        self.commit('topic')
        self.review('topic')
        self.assertEqual(self.land('topic'), 0)
        self.assertTrue((second/'src/new').exists())


if __name__ == '__main__':
    unittest.main()

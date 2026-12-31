"""Run with python -m unittest discover -s tests -p test_land_review.py."""
import json
import sys
import unittest
import test_land as fixture

git = fixture.git


class Review(unittest.TestCase):
    config = fixture.Land.config
    write = fixture.Land.write
    commit = fixture.Land.commit
    branch = fixture.Land.branch
    call = fixture.Land.call
    land = fixture.Land.land
    trunk = fixture.Land.trunk
    spec = fixture.Land.spec

    def setUp(self):
        fixture.Land.setUp(self)
        fixture.Land.proving(self)

    def rules(self, *rules):
        path = self.repo / '.agents/land.json'
        data = json.loads(path.read_text())
        data['plant'] = rules
        self.write('.agents/land.json', json.dumps(data))
        self.commit('rules')
        git(self.repo, 'push', '-q', 'origin', 'main')

    def blocked(self, files=None):
        if files:
            self.branch('topic', files, reviewed=False)
        before = self.trunk()
        result = self.land('topic')
        self.assertEqual(before, self.trunk(), self.out.getvalue())
        self.assertNotEqual(result, 0)

    def test_no_operator(self):
        self.blocked({'app/old.py': 'OLD = 2\n'})

    def test_deletion_even_with_caught_bug(self):
        git(self.repo, 'checkout', '-qb', 'topic')
        git(self.repo, 'rm', 'app/old.py')
        self.write('app/adult.py', 'def adult(age, member): return age >= 18\n')
        self.write('spec/test_adult.py', self.spec(('18, True', True)))
        self.commit('remove old and add tested code')
        git(self.repo, 'checkout', '-q', 'main')
        self.blocked()

    def test_added_skip(self):
        path = self.repo / 'spec/test_old.py'
        self.blocked({'spec/test_old.py': path.read_text().replace(
            '    def test_a', '    @unittest.skip("pending")\n    def test_a')})

    def test_rebased_core(self):
        git(self.repo, 'checkout', '-qb', 'topic')
        self.write('app/core.py', 'ACTIVE = True\n')
        self.commit('enable')
        git(self.repo, 'rm', 'app/core.py')
        self.write('notes.md', 'notes')
        self.commit('undo and document')
        git(self.repo, 'checkout', '-q', 'main')
        self.write('readme.md', 'diverge')
        self.commit('diverge')
        git(self.repo, 'cherry-pick', 'topic~')
        git(self.repo, 'push', '-q', 'origin', 'main')
        self.land('topic')
        self.assertIn('app/core.py', git(self.remote, 'ls-tree', '-r', '--name-only', 'main'))

    def test_invalid_excludes_everything(self):
        self.rules({'files': ['app/*.py'], 'run': [sys.executable, '-c',
                    'from app.old import OLD; assert OLD'], 'invalid': '.*'})
        self.blocked({'app/old.py': 'OLD = True\n'})

    def test_repeat_failure_unrelated_to_source(self):
        self.rules({'files': ['app/*.py'], 'run': [sys.executable, '-c',
                    'open("result.tmp", "x").close()']})
        self.blocked({'app/old.py': 'OLD = True\n'})

    def test_unrelated_broken_rule(self):
        self.rules({'files': ['other/*'], 'run': [sys.executable, '-m', 'missing_suite']},
                   {'files': ['app/*.py'], 'run': [sys.executable, '-c',
                    'from app.old import OLD; assert OLD']})
        self.branch('topic', {'app/old.py': 'OLD = True\n'}, reviewed=False)
        self.assertEqual(self.land('topic'), 0, self.out.getvalue())

    def test_no_prefix(self):
        git(self.repo, 'config', 'diff.noprefix', 'true')
        self.blocked({'app/old.py': 'OLD = True\n'})

    def test_quoted_core(self):
        git(self.repo, 'config', 'core.quotePath', 'true')
        self.rules({'files': ['*'], 'run': [sys.executable, '-c', 'pass']})
        self.blocked({'app/core\u00e9.py': 'OLD = True\n'})

    def test_mode_only(self):
        git(self.repo, 'checkout', '-qb', 'topic')
        git(self.repo, 'update-index', '--chmod=+x', 'app/old.py')
        git(self.repo, 'commit', '-qm', 'make executable')
        git(self.repo, 'checkout', '-q', 'main')
        self.blocked()

    def test_binary(self):
        self.blocked({'app/old.py': 'OLD = True\0\n'})

    def test_rename(self):
        git(self.repo, 'checkout', '-qb', 'topic')
        git(self.repo, 'mv', 'app/old.py', 'app/new.py')
        self.commit('move module')
        git(self.repo, 'checkout', '-q', 'main')
        self.blocked()

    def test_comment_is_not_code(self):
        self.branch('topic', {'app/adult.py': 'def adult(age, member): return age >= 18  #True for adults\n',
                              'spec/test_adult.py': self.spec(('18, True', True), ('17, True', False))},
                    reviewed=False)
        self.assertEqual(self.land('topic'), 0, self.out.getvalue())

    def test_floor_division_is_not_a_comment(self):
        self.blocked({'app/old.py': 'OLD = 10 // 2 + 1\n'})

    def test_always_failing_matching_rule(self):
        self.rules({'files': ['app/*.py'], 'run': [sys.executable, '-m', 'missing_suite']})
        self.blocked({'app/old.py': 'OLD = True\n'})

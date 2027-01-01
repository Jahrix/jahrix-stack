"""A checkout inside another one is asked about its own folders."""
import subprocess
import unittest

import test_disk


class Nested(test_disk.DiskPrune):
    def test_a_script_tracked_in_a_nested_checkout_stays(self):
        outer = self.init_repo('mod', '.worktrees/\n')
        inner = self.init_repo('mod/.worktrees/feat', 'build/\n')
        (inner / 'build.gradle').write_text('', encoding='utf-8')
        script = inner / 'build/release.sh'
        script.parent.mkdir()
        script.write_text('old\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(inner), 'add', '-f', 'build/release.sh', 'build.gradle'], env=self.env, check=True)
        subprocess.run(['git', '-C', str(inner), 'commit', '-qm', 'release script'], env=self.env, check=True)
        script.write_text('his edit\n', encoding='utf-8')
        test_disk.age_tree(inner / 'build', 100)
        target = self.make_cargo_target(self.init_repo('mod/.worktrees/old'))
        planned = test_disk.disk.plan([self.root])
        test_disk.disk.execute(planned, apply=True)
        self.assertEqual(script.read_text(encoding='utf-8'), 'his edit\n')
        self.assertFalse(target.exists(), 'build output in a nested checkout still goes')
        self.assertTrue(outer.is_dir())



def load_tests(loader, tests, pattern):
    return unittest.TestSuite([Nested('test_a_script_tracked_in_a_nested_checkout_stays')])


if __name__ == '__main__':
    unittest.main()

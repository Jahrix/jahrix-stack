"""The guards against real Git repositories and real hook calls. Nothing leaves the computer."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which('git')
SH = shutil.which('sh') or str(Path(GIT).parents[1]/'bin/sh.exe')
GATE = {'trunk': 'main', 'gate': [{'run': [Path(sys.executable).as_posix(), 'suite.py'], 'count': r'ran (\d+)', 'min': 1}]}


def shell(command):
    call = json.dumps({'tool_input': {'command': command}, 'cwd': str(ROOT)})
    done = subprocess.run([SH, (ROOT/'guards/shell/bash-gate.sh').as_posix()], input=call, capture_output=True, text=True, encoding='utf-8')
    return done.returncode == 2 or '"deny"' in done.stdout


class Shell(unittest.TestCase):
    def check(self, commands, blocked):
        with ThreadPoolExecutor(6) as pool:
            wrong = [c for c, got in zip(commands, pool.map(shell, commands)) if got != blocked]
        self.assertEqual(wrong, [])

    def test_blocks_what_reaches_somebody_else(self):
        self.check(['pkill java', 'cd x\npkill -f server', 'kill $(pgrep -f server)', 'lsof -i :3000 -t | xargs kill -9',
                    'taskkill //F //IM java.exe', 'taskkill /IM java.exe', 'Stop-Process -Name java', 'Get-Process java | Stop-Process',
                    'gh issue create -R someone/else -t x', 'gh pr comment 3 --repo other/x -b hi',
                    'gh api repos/other/x/issues -f title=a', 'gh api repos/other/x/pulls/3 -X PATCH', './gradlew build --rerun-tasks',
                    'cd a && ./gradlew test | tail -5'], True)

    def test_leaves_ordinary_work_alone(self):
        self.check(['ls -la', 'kill 1234', 'taskkill //PID 12 //F', 'Stop-Process -Id 12', 'JAH_OK=1 pkill java',
                    'gh api repos/other/x/pulls/3', 'gh pr view 3 --repo other/x', 'gh api repos/Jahrix/x/issues -f title=a',
                    'gh pr create -R aurelia-works/x --base master', 'echo "never use --rerun-tasks"',
                    'rm out.log; python tests/a.py', 'git checkout main && cat tests/a.py', './gradlew compileJava',
                    'STALE_PROVEN=1 ./gradlew compileJava --rerun-tasks'], False)


class Repository(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.repo, self.remote = self.home/'work', self.home/'remote.git'
        self.env = {**os.environ, 'GIT_CONFIG_GLOBAL': str(self.home/'config'), 'GIT_CONFIG_NOSYSTEM': '1'}
        for name in ('SKIP_HOOKS', 'JAH_OK'):
            self.env.pop(name, None)
        (self.home/'config').write_text(f'[user]\nname=t\nemail=t@example.invalid\n[init]\ndefaultBranch=main\n[core]\n'
                                        f'autocrlf=false\nhooksPath={(ROOT/"guards/git").as_posix()}\n')
        subprocess.run([GIT, 'init', '-q', '--bare', str(self.remote)], env=self.env, check=True)
        subprocess.run([GIT, 'init', '-q', str(self.repo)], env=self.env, check=True)
        self.git('remote', 'add', 'origin', str(self.remote))
        self.write('AGENTS.md', 'opts in')
        self.write('app.py', 'def one():\n    return 1\n')
        self.write('tests/test_app.py', 'assert True\n')
        self.write('suite.py', 'print("ran 3")\n')
        self.commit('feat(app): it starts working')
        self.git('push', '-q', '-u', 'origin', 'main')
        self.git('remote', 'set-head', 'origin', 'main')

    def git(self, *args, ok=True, **env):
        done = subprocess.run([GIT, '-C', str(self.repo), *args], env={**self.env, **env}, capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(done.returncode == 0, ok, done.stdout + done.stderr)
        return done.stderr

    def write(self, name, text):
        path = self.repo/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='\n')

    def commit(self, title='fix(app): the count is right again', ok=True, **env):
        self.git('add', '-A')
        return self.git('commit', '-qm', title, ok=ok, **env)

    def gated(self):
        self.write('.agents/land.json', json.dumps(GATE))
        self.commit('ci(land): a broken app stays off main')
        self.git('push', '-q', 'origin', 'main')


class Commits(Repository):
    def test_a_lone_deleted_test_is_blocked(self):
        (self.repo/'tests/test_app.py').unlink()
        self.assertIn('only deletes tests', self.commit(ok=False))
        self.commit(JAH_OK='1')

    def test_a_note_does_not_excuse_it(self):
        (self.repo/'tests/test_app.py').unlink()
        self.write('README.md', 'gone')
        self.commit(ok=False)

    def test_a_test_may_go_with_its_code_or_move(self):
        (self.repo/'tests/test_app.py').unlink()
        (self.repo/'app.py').unlink()
        self.commit()
        self.write('tests/test_other.py', 'assert 1 == 1, "a longer line so Git sees the move"\n')
        self.commit()
        self.git('mv', 'tests/test_other.py', 'tests/test_moved.py')
        self.commit()

    def test_a_huge_file_is_blocked(self):
        self.write('ok.txt', 'small')
        with (self.repo/'zé huge.dat').open('wb') as file:
            file.truncate(51 * 1024 * 1024)
        self.assertIn('51 MB staged', self.commit(ok=False))

    def test_build_output_is_blocked(self):
        self.write('build/a.class', 'x')
        self.assertIn('build output', self.commit(ok=False))


class Pushes(Repository):
    def test_without_a_gate_the_trunk_only_moves_forward(self):
        self.write('app.py', 'def one():\n    return 2 - 1\n')
        self.commit()
        self.git('push', '-q', 'origin', 'main')
        self.git('reset', '-q', '--hard', 'HEAD~1')
        self.assertIn('rewinds', self.git('push', '-qf', 'origin', 'main', ok=False))
        self.assertIn('deletes', self.git('push', '-q', 'origin', ':main', ok=False))
        self.git('push', '-qf', 'origin', 'main', JAH_OK='1')

    def test_a_branch_moves_freely(self):
        self.gated()
        self.git('switch', '-qc', 'fix/a')
        self.write('app.py', 'def one():\n    return 3\n')
        self.commit()
        self.git('push', '-q', 'origin', 'fix/a')
        self.git('commit', '-q', '--amend', '-m', 'fix(app): the count is three now')
        self.git('push', '-qf', 'origin', 'fix/a')

    def test_with_a_gate_only_a_landing_reaches_the_trunk(self):
        self.gated()
        self.git('switch', '-qc', 'fix/a')
        self.write('app.py', 'def one():\n    return 3\n')
        self.commit()
        self.assertIn('lands through its gate', self.git('push', '-q', 'origin', 'fix/a:main', ok=False))
        self.assertIn('lands through its gate', self.git('push', '-q', 'origin', 'HEAD:refs/heads/main', ok=False))
        land = [sys.executable, str(ROOT/'tools/land.py')]
        evidence = self.home/'evidence.md'
        evidence.write_text('- ran suite.py against the branch and read the difference\n')
        for step in (['verdict', str(self.repo), 'fix/a', 'PASS', '--builder', 'a', '--reviewer', 'b', '--evidence', str(evidence)],
                     ['run', str(self.repo), 'fix/a', '--push']):
            done = subprocess.run([*land, *step], env=self.env, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('landed: fix/a', done.stdout)

    def test_an_old_landing_opens_nothing(self):
        self.gated()
        self.write('app.py', 'def one():\n    return 4\n')
        self.commit()
        head = subprocess.run([GIT, '-C', str(self.repo), 'rev-parse', 'HEAD'], env=self.env, capture_output=True, text=True).stdout
        folder = self.repo/'.git/land'
        folder.mkdir()
        (folder/f'gate-{head[:12]}-1-x.log').write_text('ran 3')
        (folder/'lock').write_bytes(b'')
        self.git('push', '-q', 'origin', 'main', ok=False)


if __name__ == '__main__':
    unittest.main()

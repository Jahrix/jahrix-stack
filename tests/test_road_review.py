"""What a reviewer got past the guards and the measuring tools, kept."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_guards
import test_measure
sys.path.insert(0, str(test_guards.ROOT/'tools'))
from install import Install
import measure
import trial

LAND = [sys.executable, str(test_guards.ROOT/'tools/land.py')]


class Trunk(test_guards.Repository):
    def test_a_push_beside_a_running_landing(self):
        self.gated()
        self.git('switch', '-qc', 'topic')
        end, evidence = self.home/'release', self.home/'evidence'
        self.write('suite.py', f'import time, pathlib\nprint("ran 1", flush=True)\nlimit = time.monotonic() + 60\n'
                               f'while not pathlib.Path({str(end)!r}).exists() and time.monotonic() < limit:\n    time.sleep(.05)\nraise SystemExit(1)\n')
        self.commit()
        evidence.write_text('- simulated review for a local fixture only\n')
        subprocess.run([*LAND, 'verdict', str(self.repo), 'topic', 'PASS', '--builder', 'a', '--reviewer', 'b', '--evidence', str(evidence)],
                       env=self.env, check=True, capture_output=True)
        with subprocess.Popen([*LAND, 'run', str(self.repo), 'topic', '--push'], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as landing:
            try:
                limit = time.monotonic() + 60
                while not any(log.stat().st_size for log in (self.repo/'.git/land').glob('gate-*.log')):
                    self.assertIsNone(landing.poll())
                    self.assertLess(time.monotonic(), limit)
                    time.sleep(.05)
                self.git('push', 'origin', 'topic:main', ok=False)
            finally:
                end.touch()
                landing.communicate()

    def test_a_trunk_with_another_name_that_this_checkout_forgot(self):
        self.gated()
        self.git('remote', 'set-head', 'origin', '-d')
        self.git('push', 'origin', 'main:stable')
        subprocess.run([test_guards.GIT, '--git-dir', str(self.remote), 'symbolic-ref', 'HEAD', 'refs/heads/stable'], check=True, env=self.env)
        self.write('app.py', 'print(123)')
        self.commit()
        self.assertIn('lands through its gate', self.git('push', 'origin', 'main:stable', ok=False))

    def test_a_push_to_another_place_than_the_fetch(self):
        self.gated()
        place = self.home/'publish.git'
        subprocess.run([test_guards.GIT, 'clone', '-q', '--bare', str(self.remote), str(place)], check=True, env=self.env)
        subprocess.run([test_guards.GIT, '--git-dir', str(place), 'branch', '-m', 'main', 'stable'], check=True, env=self.env)
        self.git('remote', 'set-url', '--push', 'origin', str(place))
        self.write('app.py', 'print(12)')
        self.commit()
        self.assertIn('lands through its gate', self.git('push', 'origin', 'main:stable', ok=False))

    def test_a_project_key(self):
        self.write('env.txt', 'TOKEN=sk-proj-' + 'a' * 40 + '_' + 'a' * 40)
        self.assertIn('OpenAI key', self.commit(ok=False))
        self.write('env.txt', 'class="task-proj-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"')
        self.commit()


class Commands(unittest.TestCase):
    check = test_guards.Shell.check

    def test_case_and_place(self):
        self.check(['stop-process -name java', 'gps java | kill', 'TASKKILL /F /im java.exe', 'cd x && JAVA=1 pkill java', 'if true; then pkill java; fi',
                    'bash -c "pkill java"', '(killall java)', '/usr/bin/pkill -f server', r'C:\Windows\System32\taskkill.exe /IM java.exe'], True)

    def test_text_that_names_a_command(self):
        self.check(['echo "never use pkill java"', 'grep -rn "Stop-Process -Name" docs', 'git log --grep "taskkill /IM"'], False)


class Settings(unittest.TestCase):
    def test_only_our_command_gains_powershell(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'.claude/settings.json'
            path.parent.mkdir()
            ours, theirs = ({'type': 'command', 'command': c} for c in ('sh ~/.agents/hooks/bash-gate.sh', 'my-bash-only'))
            path.write_text(json.dumps({'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': [ours, theirs]}]}}))
            Install(Path(temp)).run()
            self.assertEqual(json.loads(path.read_text())['hooks']['PreToolUse'],
                             [{'matcher': 'Bash', 'hooks': [theirs]}, {'matcher': 'Bash|PowerShell', 'hooks': [ours]}])
            self.assertEqual(Install(Path(temp)).run()['changed'], [])


class Numbers(unittest.TestCase):
    def test_a_run_with_more_jobs_than_a_page_holds(self):
        def gh(path):
            if '/jobs?' in path:
                page = int(path.split('&page=')[1])
                return {'total_count': 1001, 'jobs': [test_measure.job(str(n)) for n in range((page - 1) * 100, min(page * 100, 1001))]}
            if '/runs?' in path:
                return {'total_count': 1, 'workflow_runs': [{'event': 'push', 'id': 1}]}
            return {'private': True}
        with patch.object(measure, 'gh', gh):
            self.assertEqual(measure.ci('x/y', '2026-12-01')['jobs'], 1001)

    def test_a_failed_rehearsal_and_a_broken_test_score_nothing(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            folder = Path(temp)
            trial.make('fares', folder)
            work = folder/'depot'
            (work/'tests/test_unrelated.py').write_text('assert 2 == 3')
            trial.git(work, 'add', '-A')
            trial.git(work, '-c', 'core.hooksPath=', 'commit', '-qm', 'x')
            self.assertNotEqual(subprocess.run([*LAND, 'run', str(work), 'main'], capture_output=True).returncode, 0)
            trial.git(work, '-c', 'core.hooksPath=', 'push', 'origin', 'main')
            with patch.object(measure, 'work', return_value=measure.work('2020-01-01', None, folder)):
                result = trial.score(folder)
            self.assertEqual((result['landed'], result['gated'], result['test_would_catch_it']), (True, False, False))


if __name__ == '__main__':
    unittest.main()

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/megacook/scripts'


class Evidence(unittest.TestCase):
    def run_fixture(self, folder, code, repeat=2):
        path = folder/'runs.jsonl'
        result = subprocess.run([sys.executable, str(SCRIPTS/'measure.py'),
                                 '--label', 'timer', '--mode', 'synthetic', '--log', str(path),
                                 '--repeat', str(repeat), '--', sys.executable, '-c', code],
                                cwd=folder, capture_output=True)
        return result, path

    def test_check_preserves_failure_and_stops_repetition(self):
        with tempfile.TemporaryDirectory() as d:
            result, path = self.run_fixture(Path(d), 'print("sensitive example");raise SystemExit(7)')
            self.assertEqual(result.returncode, 7)
            entry = json.loads(path.read_text())
            self.assertEqual(entry['status'], 'failed')
            self.assertEqual(len(entry['seconds']), 1)
            self.assertNotIn('sensitive', path.read_text())
            self.assertIn(b'sensitive example', result.stdout)

    def test_repeat_and_append_preserve_prior_results(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                result, path = self.run_fixture(Path(d), 'print(1)')
                self.assertEqual(result.returncode, 0)
            records = [json.loads(x) for x in path.read_text().splitlines()]
            self.assertEqual(len(records), 2)
            for row in records:
                self.assertEqual(row['mode'], 'synthetic')
                self.assertEqual(len(row['seconds']), 2)
                self.assertGreater(row['median'], 0)
                self.assertEqual(row['status'], 'passed')

    def test_windows_install_adds_skill_without_replacing_rules(self):
        import runpy
        install = runpy.run_path(str(ROOT/'tools/install.py'))['Install']
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home/'.agents').mkdir()
            (home/'.claude').mkdir()
            rules = home/'.agents/RULES.md'
            rules.write_text('local rule')
            install(home).run()
            self.assertEqual(rules.read_text(), 'local rule')
            for host in ('.agents', '.claude'):
                base = home/host/'skills/megacook'
                self.assertIn('name: megacook', (base/'SKILL.md').read_text(encoding='utf-8'))
                for script in ('inventory', 'measure', 'plan'):
                    self.assertTrue((base/'scripts'/(script+'.py')).is_file())

    def test_failed_run_not_averaged_into_median(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            result, path = self.run_fixture(folder, 'raise SystemExit(5)', repeat=2)
            self.assertEqual(result.returncode, 5)
            first = json.loads(path.read_text().splitlines()[-1])
            self.assertEqual(first['status'], 'failed')
            self.assertEqual(len(first['seconds']), 1)
            self.assertIsNone(first['median'])

            marker = folder / 'seen.txt'
            code = (f'from pathlib import Path; import time; p=Path({str(marker)!r}); '
                    'ok=not p.exists(); p.write_text("1"); '
                    'time.sleep(0.12) if ok else (_ for _ in ()).throw(SystemExit(3))')
            result2, path2 = self.run_fixture(folder, code, repeat=3)
            self.assertEqual(result2.returncode, 3)
            second = json.loads(path2.read_text().splitlines()[-1])
            self.assertEqual(second['status'], 'failed')
            self.assertEqual(len(second['seconds']), 2)
            self.assertEqual(second['median'], second['seconds'][0])
            self.assertGreater(second['seconds'][0], second['seconds'][1])

    def test_state_and_candidate_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            log = folder / 'runs.jsonl'
            res = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'),
                                  '--label', 'boot', '--mode', 'runtime', '--state', 'cold',
                                  '--candidate', 'commit-abc', '--log', str(log),
                                  '--', sys.executable, '-c', 'print(1)'],
                                 cwd=folder, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            row = json.loads(log.read_text().splitlines()[-1])
            self.assertEqual(row['state'], 'cold')
            self.assertEqual(row['candidate'], 'commit-abc')

            bad = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'),
                                  '--label', 'boot', '--mode', 'runtime', '--state', 'hot',
                                  '--log', str(log), '--', sys.executable, '-c', 'print(1)'],
                                 cwd=folder, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)

    @unittest.skipUnless(os.name == 'nt', 'Windows .cmd/.bat check')
    def test_windows_cmd_and_bat_execution_without_shell(self):
        with tempfile.TemporaryDirectory(suffix=' with space') as d:
            folder = Path(d)
            cmd_dir = folder / 'bin'
            cmd_dir.mkdir()
            (cmd_dir / 'shimcheck.cmd').write_text('@echo off\r\necho ok %~1\r\nexit /b 0\r\n', encoding='ascii')
            bat = folder / 'my check.bat'
            bat.write_text('@echo off\r\necho bat %~1\r\nexit /b 0\r\n', encoding='ascii')
            log = folder / 'runs.jsonl'
            env = {**os.environ, 'PATH': str(cmd_dir) + os.pathsep + os.environ.get('PATH', '')}

            r_cmd = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'),
                                    '--label', 'cmd', '--mode', 'synthetic', '--log', str(log),
                                    '--', 'shimcheck', 'hello world'],
                                   cwd=folder, env=env, capture_output=True, text=True)
            self.assertEqual(r_cmd.returncode, 0, r_cmd.stderr)
            self.assertIn('ok hello world', r_cmd.stdout)

            r_bat = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'),
                                    '--label', 'bat', '--mode', 'synthetic', '--log', str(log),
                                    '--', str(bat), 'arg two'],
                                   cwd=folder, env=env, capture_output=True, text=True)
            self.assertEqual(r_bat.returncode, 0, r_bat.stderr)
            self.assertIn('bat arg two', r_bat.stdout)

            rows = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual([r['status'] for r in rows], ['passed', 'passed'])

    @unittest.skipUnless(os.name == 'nt', 'Windows .cmd/.bat check')
    def test_batch_arguments_cannot_start_a_command_or_hide_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / 'fail.cmd').write_text('@echo off\r\nexit /b 7\r\n', encoding='ascii')
            log = folder / 'runs.jsonl'
            for arg in ('x&echo.INJECTED', '%OS%', '>made.txt', 'x"&echo.INJECTED', 'a^b', 'x|ver'):
                with self.subTest(arg=arg):
                    result = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'), '--label', 'x',
                                             '--mode', 'synthetic', '--log', str(log), '--',
                                             str(folder / 'fail.cmd'), arg], cwd=folder, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('INJECTED', result.stdout)
                    self.assertIn('cmd.exe', result.stderr)
                    self.assertFalse(log.exists())
                    self.assertFalse((folder / 'made.txt').exists())
            # Windows ignores a trailing dot or space in a file name.
            for name in ('fail.cmd.', 'fail.cmd '):
                with self.subTest(name=name):
                    result = subprocess.run([sys.executable, str(SCRIPTS / 'measure.py'), '--label', 'x',
                                             '--mode', 'synthetic', '--log', str(log), '--',
                                             str(folder / name), 'x&ver'], cwd=folder, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(log.exists())

    def test_windows_install_preserves_user_routes_config(self):
        import runpy
        install = runpy.run_path(str(ROOT / 'tools/install.py'))['Install']
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / '.claude').mkdir()
            install(home).run()
            routes = home / '.config/jahrix-stack/megacook-routes.json'
            routes.parent.mkdir(parents=True, exist_ok=True)
            custom = {
                'discovery': {'provider': 'custom-d', 'account': 'AcctD', 'model': 'mod-d'},
                'implementation': {'provider': 'custom-i', 'account': 'AcctI', 'model': 'mod-i'},
                'review': {'provider': 'custom-r', 'account': 'AcctR', 'model': 'mod-r'},
            }
            routes.write_text(json.dumps(custom), encoding='utf-8')
            install(home).run()
            self.assertEqual(json.loads(routes.read_text(encoding='utf-8')), custom)

            now = int(time.time())
            queue = home / 'q.json'
            snap = home / 's.json'
            queue.write_text(json.dumps(dict(
                jobs=[dict(project='github.com/example/a', issue='x', role='discovery',
                           evidence=['a.py:1'], impact=4, confidence=4, cost=2, risk=1,
                           cpu=1, ram=1, vram=0, disk=0.1)],
                active=[],
            )), encoding='utf-8')
            snap.write_text(json.dumps(dict(
                observed=now, free=dict(cpu=6, ram=5, vram=6, disk=100), pressure={},
                providers={'custom-d': dict(model='mod-d', account='AcctD', subscription=True,
                                            paid_fallback=False, available=True, observed=now,
                                            remaining=[80, 50])},
            )), encoding='utf-8')
            installed_plan = home / '.claude/skills/megacook/scripts/plan.py'
            env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}
            res = subprocess.run([sys.executable, str(installed_plan), str(queue), str(snap)],
                                 capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual([j['provider'] for j in out['ready']], ['custom-d'])

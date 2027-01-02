"""How many workers run at once: three without a word from the user, or what the machine carries."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/megacook/scripts/plan.py'
spec = importlib.util.spec_from_file_location('megacook_plan_workers', SCRIPT)
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)
NOW = 1_800_000_000
ROUTES = {role: ('p', 'a', 'm') for role in plan.ROUTES}


def job(n, **more):
    return dict(project=f'local:r{n}', issue=f'i{n}', role='discovery', evidence=['x'], impact=3, confidence=3, cost=2, risk=2, cpu=1, ram=1, vram=0, disk=1, **more)


def state(**free):
    return dict(observed=NOW, pressure={'memory': 'none'}, free={**dict(cpu=12, ram=8, vram=4, disk=60), **free},
                providers={'p': dict(account='a', model='m', subscription=True, paid_fallback=False, available=True, observed=NOW, remaining=[90, 90])})


def ready(count, workers=None, active=(), **free):
    return len(plan.allocate([job(n) for n in range(count)], state(**free), list(active), now=NOW, routes=ROUTES, workers=workers)['ready'])


class Workers(unittest.TestCase):
    def test_three_without_a_word_from_the_user(self):
        self.assertEqual(ready(6), 3)
        self.assertEqual(ready(6, active=[job(90), job(91)]), 1)

    def test_a_number_from_the_user_counts(self):
        self.assertEqual([ready(6, 1), ready(6, 5)], [1, 5])

    def test_adaptive_stops_where_the_machine_does(self):
        # 8 GB less the reserve of 1.5 carries six jobs of 1 GB, 4.6 GB carries three, and 12 cores less one carry eleven.
        self.assertEqual([ready(20, 'adaptive'), ready(20, 'adaptive', ram=4.6), ready(20, 'adaptive', ram=64)], [6, 3, 11])

    def test_adaptive_starts_nobody_when_memory_is_short(self):
        self.assertEqual(ready(6, 'adaptive', ram=1), 0)
        self.assertEqual(ready(6, 'adaptive', disk=5.5), 0)

    def test_anything_else_is_refused(self):
        for wrong in (0, -1, 2.5, True, 'many', []):
            with self.subTest(wrong), self.assertRaises(ValueError):
                ready(1, wrong)

    def test_the_queue_file_names_it(self):
        with tempfile.TemporaryDirectory() as folder:
            queue, sample = Path(folder) / 'q.json', Path(folder) / 's.json'
            queue.write_text(json.dumps({'jobs': [], 'active': [], 'workers': 'none at all'}), encoding='utf-8')
            sample.write_text('{}', encoding='utf-8')
            done = subprocess.run([sys.executable, str(SCRIPT), str(queue), str(sample)], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(done.returncode, 2)
            self.assertIn('workers must be', done.stderr)


if __name__ == '__main__':
    unittest.main()

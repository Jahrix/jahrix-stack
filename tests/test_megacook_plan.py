import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/megacook/scripts'
sys.path.insert(0, str(SCRIPTS))
import plan as megacook_plan
from plan import allocate, rank

NOW = 1_800_000_000
NEON = 'antigravity'
OPUS = 'claudeAgent_2'


def provider(model, name):
    return dict(model=model, account=name, subscription=True, paid_fallback=False,
                available=True, observed=NOW, remaining=[80, 35])


def job(key, role='discovery', **changes):
    item = dict(project='github.com/example/a', issue=key, role=role, evidence=['a.py:42'],
                impact=4, confidence=4, cost=2, risk=1, cpu=1, ram=1, vram=0, disk=0.1)
    item.update(changes)
    return item


class Schedule(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(observed=NOW, free=dict(cpu=6, ram=5, vram=6, disk=100), pressure={},
                             providers={NEON: provider('gemini-4-neon', 'Antigravity'),
                                        OPUS: provider('claude-opus-5-6', 'Jahrix2'),
                                        'claudeAgent': provider('claude-sonnet-5-6', 'Claude')})
        self.jobs = [job('loader'), job('timer', 'implementation', checkout='voice', isolated=True)]

    def run_plan(self, jobs=None, active=()):
        return allocate(self.jobs if jobs is None else jobs, self.snapshot, active, now=NOW)

    def test_provider_quota_is_per_account_and_all_windows_matter(self):
        self.snapshot['providers'][OPUS]['remaining'] = [100, 0]
        plan = self.run_plan()
        self.assertEqual([x['provider'] for x in plan['ready']], [NEON])
        self.assertIn('quota', plan['held'][0]['reason'])

    def test_no_main_account_billing_or_substitute(self):
        for patch in [dict(account='Claude'), dict(model='unknown'), dict(paid_fallback=True),
                      dict(subscription=False), dict(available=False), dict(remaining=[]),
                      dict(remaining=[100, None]), dict(remaining=[True, 55]),
                      dict(remaining=[100, 101]), dict(remaining=[100, float('nan')]),
                      dict(observed=NOW-1800), dict(observed=NOW+100)]:
            with self.subTest(patch=patch):
                ctx = copy.deepcopy(self.snapshot)
                ctx['providers'][OPUS].update(patch)
                self.assertFalse(allocate(self.jobs[1:], ctx, [], now=NOW)['ready'])
        del self.snapshot['providers'][OPUS]['paid_fallback']
        self.snapshot['providers']['claudeAgent'] = provider('claude-opus-5-6', 'Claude')
        self.assertFalse(self.run_plan(self.jobs[1:])['ready'])

    def test_dedup_merges_evidence_and_blocks_duplicate_active_work(self):
        dup = job('  LOADER ', evidence=['b.java:7'], impact=5)
        plan = self.run_plan([self.jobs[0], dup])
        one, = plan['ready']
        self.assertEqual(set(one['evidence']), {'a.py:42', 'b.java:7'})
        self.assertEqual(one['impact'], 5)
        self.assertFalse(self.run_plan([dup], [one])['ready'])

    def test_exclusive_checkout_and_capacity_do_not_block_independent_work(self):
        active = [job('writer', 'implementation', isolated=True, checkout='voice', slots=1)]
        gpu = job('frames', vram=7, impact=5)
        independent = job('fixtures', project='github.com/example/b')
        plan = self.run_plan([*self.jobs, gpu, independent], active)
        self.assertEqual({j['issue'] for j in plan['ready']}, {'loader', 'fixtures'})
        self.assertEqual(len(plan['held']), 2)
        self.assertFalse(self.run_plan([job('too big', ram=8)])['ready'])
        self.assertEqual(len(self.run_plan([job(str(i)) for i in range(5)])['ready']), 3)

    def test_slot_accounting_and_safety(self):
        self.assertEqual(len(self.run_plan([job('swarm', slots=2), *self.jobs])['ready']), 2)
        self.assertFalse(self.run_plan(active=[job('busy', slots=3)])['ready'])
        self.assertFalse(self.run_plan([job('write', 'implementation')])['ready'])
        self.assertFalse(self.run_plan([job('repeat', attempts=3)])['ready'])
        self.assertFalse(self.run_plan([job('unverified', evidence=[])])['ready'])
        self.assertFalse(self.run_plan([job('review', 'review')])['ready'])
        self.assertTrue(self.run_plan([job('review', 'review', candidate='git:abc', builder='run:1')])['ready'])

    def test_pressure_missing_counters_and_stale_readings(self):
        self.snapshot['pressure']['memory'] = 'severe'
        self.assertFalse(self.run_plan()['ready'])
        self.snapshot['pressure'].clear()
        self.snapshot['free']['vram'] = None
        self.assertEqual(len(self.run_plan([job('gpu', vram=1), job('cpu')])['ready']), 1)
        self.snapshot['observed'] -= 3600
        self.assertFalse(self.run_plan()['ready'])

    def test_priority_and_bad_input(self):
        normal = job('normal')
        for update in [dict(impact=3), dict(confidence=2), dict(cost=4), dict(risk=5)]:
            self.assertGreater(rank(normal), rank(job('lower', **update)))
        for update in [dict(ram=-1), dict(cpu=float('nan')), dict(slots=0), dict(impact=True),
                       dict(role='unknown'), dict(cost=0)]:
            with self.assertRaises(ValueError):
                self.run_plan([job('bad', **update)])

    def test_pressure_memory_elevated_and_unknown_levels(self):
        self.snapshot['free']['ram'] = 5.5  # 4.0 over 1.5 reserve -> 2.0 when elevated
        for key in ('memory', 'ram'):
            with self.subTest(pressure_key=key):
                ctx = copy.deepcopy(self.snapshot)
                ctx['pressure'] = {key: 'elevated'}
                res = allocate([job('big', ram=3), job('small', ram=2)], ctx, [], now=NOW)
                self.assertEqual([j['issue'] for j in res['ready']], ['small'])
                self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('big', 'machine headroom')])

        for bad in ({'memory': 'critical'}, {'memory': 'severe'}, {'memory': 'high'},
                    {'cpu': 'critical'}, {'io': 'severe'}, {'disk': 'high'},
                    {'memory': None}, {'cpu': 1}, {'io': 'unknown'}):
            with self.subTest(pressure=bad):
                ctx = copy.deepcopy(self.snapshot)
                ctx['pressure'] = bad
                res = allocate([job('zero-disk', disk=0)], ctx, [], now=NOW)
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'machine headroom')

    def test_checkout_and_project_normalization(self):
        active = [job('writer', 'implementation', isolated=True, checkout='C:/work/wt1')]
        for variant in ('C:\\work\\wt1', 'C:/work/wt1/', 'c:/work/wt1'):
            with self.subTest(variant=variant):
                res = self.run_plan([job('other', 'implementation', isolated=True, checkout=variant)], active)
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'already owned')

        queued = [
            job('first', 'implementation', isolated=True, checkout='C:/work/wt2', impact=5),
            job('second', 'implementation', isolated=True, checkout='c:\\work\\wt2\\', impact=4),
        ]
        res = self.run_plan(queued)
        self.assertEqual([j['issue'] for j in res['ready']], ['first'])
        self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('second', 'already owned')])

        dup_a = job('Fix Crash', 'implementation', project='github.com/Example/Demo',
                    checkout='C:/work/wt3', isolated=True, evidence=['a.py:1'])
        dup_b = job('fix crash', 'implementation', project='GitHub.com/example/demo',
                    checkout='c:\\work\\wt3\\', isolated=True, evidence=['b.py:2'])
        merged = self.run_plan([dup_a, dup_b])
        self.assertEqual(len(merged['ready']), 1)
        self.assertEqual(set(merged['ready'][0]['evidence']), {'a.py:1', 'b.py:2'})

        active_proj = [job('Fix Crash', project='github.com/Example/Demo')]
        busy_res = self.run_plan([job('fix crash', project='github.com/example/demo')], active_proj)
        self.assertFalse(busy_res['ready'])
        self.assertEqual(busy_res['held'][0]['reason'], 'already owned')

        non_gh = [job('same', project='git.example.com/Ns/A'), job('same', project='git.example.com/Ns/a')]
        self.assertEqual(len(self.run_plan(non_gh)['ready']), 2)

    def test_rejects_blank_fields_and_non_bool_isolated(self):
        for bad_checkout in ('', '   ', 123, None):
            with self.subTest(checkout=bad_checkout):
                res = self.run_plan([job('w', 'implementation', checkout=bad_checkout, isolated=True)])
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'require isolated checkout or patch destination')

        for bad_iso in (1, 'true', False, None):
            with self.subTest(isolated=bad_iso):
                res = self.run_plan([job('w', 'implementation', checkout='wt1', isolated=bad_iso)])
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'require isolated checkout or patch destination')

        a = job('dup-iso', 'implementation', checkout='wt1', isolated=True)
        b = job('dup-iso', 'implementation', checkout='wt1', isolated=1)
        for pair in ([a, b], [b, a]):
            res = self.run_plan(pair)
            self.assertFalse(res['ready'])
            self.assertEqual(res['held'][0]['reason'], 'reconcile duplicate scope')

        for bad_review in (dict(candidate='   ', builder='run:1'),
                           dict(candidate='git:1', builder='   '),
                           dict(candidate=123, builder='run:1'),
                           dict(candidate='git:1', builder=123)):
            with self.subTest(review=bad_review):
                res = self.run_plan([job('rev', 'review', **bad_review)])
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'require exact candidate and separate builder reference')

    def test_reserve_missing_or_below_holds_zero_need_except_missing_vram(self):
        for free_patch in (dict(disk=0.5), dict(disk=None)):
            with self.subTest(free_patch=free_patch):
                ctx = copy.deepcopy(self.snapshot)
                ctx['free'].update(free_patch)
                res = allocate([job('zero', disk=0, vram=0)], ctx, [], now=NOW)
                self.assertFalse(res['ready'])
                self.assertEqual(res['held'][0]['reason'], 'machine headroom')

        ctx = copy.deepcopy(self.snapshot)
        # A game using the graphics card must not hold work that needs none of it.
        for vram in (None, 0.2):
            ctx['free']['vram'] = vram
            for active in ([], [job('render', vram=2, pending=True)]):
                res = allocate([job('gpu', vram=1), job('cpu', vram=0)], ctx, active, now=NOW)
                self.assertEqual([j['issue'] for j in res['ready']], ['cpu'])
        ctx['free']['vram'] = None
        res = allocate([job('gpu', vram=1), job('cpu', vram=0)], ctx, [], now=NOW)
        self.assertEqual([j['issue'] for j in res['ready']], ['cpu'])

    def test_null_sections_hold_cleanly_without_crash(self):
        for section, value, expected in (
            ('pressure', None, 'machine headroom'),
            ('free', None, 'machine headroom'),
            ('providers', None, 'unconfirmed account, subscription or model'),
            ('providers', {NEON: None, OPUS: None}, 'unconfirmed account, subscription or model'),
        ):
            with self.subTest(section=section, value=value):
                ctx = copy.deepcopy(self.snapshot)
                ctx[section] = value
                res = allocate(self.jobs, ctx, [], now=NOW)
                self.assertFalse(res['ready'])
                self.assertEqual(len(res['held']), len(self.jobs))
                self.assertTrue(all(h['reason'] == expected for h in res['held']))

    def test_routes_config_override_and_strict_validation(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            cfg = home / '.config/jahrix-stack/megacook-routes.json'
            self.assertEqual(megacook_plan.load_routes(cfg), megacook_plan.ROUTES)

            custom = {
                'discovery': {'provider': 'alt-disc', 'account': 'UserA', 'model': 'm-fast'},
                'implementation': {'provider': 'alt-impl', 'account': 'UserB', 'model': 'm-strong'},
                'review': {'provider': 'alt-rev', 'account': 'UserC', 'model': 'm-review'},
            }
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(json.dumps(custom), encoding='utf-8')
            loaded = megacook_plan.load_routes(cfg)
            self.assertEqual(loaded['implementation'], ('alt-impl', 'UserB', 'm-strong'))

            snap = dict(observed=NOW, free=dict(cpu=6, ram=5, vram=6, disk=100), pressure={},
                        providers={
                            'alt-disc': provider('m-fast', 'UserA'),
                            'alt-impl': provider('m-strong', 'UserB'),
                            'alt-rev': provider('m-review', 'UserC'),
                        })
            queue_path = home / 'queue.json'
            snap_path = home / 'snap.json'
            queue_path.write_text(json.dumps(dict(jobs=self.jobs, active=[])), encoding='utf-8')
            snap_path.write_text(json.dumps(dict(snap, observed=int(os.path.getmtime(queue_path)),
                                                 providers={k: dict(v, observed=int(os.path.getmtime(queue_path)))
                                                            for k, v in snap['providers'].items()})),
                                 encoding='utf-8')
            env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}
            cli = subprocess.run([sys.executable, str(SCRIPTS / 'plan.py'), str(queue_path), str(snap_path)],
                                 capture_output=True, text=True, env=env)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            out = json.loads(cli.stdout)
            self.assertEqual({j['provider'] for j in out['ready']}, {'alt-disc', 'alt-impl'})

            invalid_payloads = [
                '{not json',
                json.dumps([]),
                json.dumps({'discovery': custom['discovery']}),  # missing roles
                json.dumps({**custom, 'extra': custom['discovery']}),  # unknown role
                json.dumps({**custom, 'review': ['alt-rev', 'UserC', 'm-review']}),  # wrong type
                json.dumps({**custom, 'review': {'provider': 'alt-rev', 'account': 'UserC'}}),  # missing key
                json.dumps({**custom, 'review': {**custom['review'], 'extra': 'x'}}),  # extra key
                json.dumps({**custom, 'review': {'provider': '   ', 'account': 'UserC', 'model': 'm-review'}}),  # blank
                json.dumps({**custom, 'review': {'provider': 'alt-rev', 'account': 123, 'model': 'm-review'}}),  # non-str
            ]
            for raw in invalid_payloads:
                with self.subTest(raw=raw[:40]):
                    cfg.write_text(raw, encoding='utf-8')
                    with self.assertRaises(ValueError):
                        megacook_plan.load_routes(cfg)
                    bad_cli = subprocess.run([sys.executable, str(SCRIPTS / 'plan.py'),
                                              str(queue_path), str(snap_path)],
                                             capture_output=True, text=True, env=env)
                    self.assertNotEqual(bad_cli.returncode, 0)
                    self.assertTrue(bad_cli.stderr.strip())

    def test_elevated_pressure_aliases_and_system_keys_halve_headroom(self):
        ctx = copy.deepcopy(self.snapshot)
        ctx['free']['disk'] = 15  # 10 over 5 reserve -> 5 when elevated
        ctx['pressure'] = {'io': 'elevated'}
        res = allocate([job('big-io', disk=6), job('small-io', disk=5)], ctx, [], now=NOW)
        self.assertEqual([j['issue'] for j in res['ready']], ['small-io'])
        self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('big-io', 'machine headroom')])

        ctx = copy.deepcopy(self.snapshot)
        ctx['free']['vram'] = 4.75  # 4 over 0.75 reserve -> 2 when elevated
        ctx['pressure'] = {'gpu': 'elevated'}
        res = allocate([job('big-gpu', vram=3), job('small-gpu', vram=2)], ctx, [], now=NOW)
        self.assertEqual([j['issue'] for j in res['ready']], ['small-gpu'])
        self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('big-gpu', 'machine headroom')])

        for key in ('overall', 'thermal'):
            with self.subTest(pressure_key=key):
                ctx = copy.deepcopy(self.snapshot)
                ctx['free'].update(cpu=5, ram=5.5, disk=15)
                ctx['pressure'] = {key: 'elevated'}
                res = allocate([job('big-ram', ram=3), job('big-cpu', cpu=3),
                                job('fits', cpu=2, ram=2, disk=5)], ctx, [], now=NOW)
                self.assertEqual([j['issue'] for j in res['ready']], ['fits'])
                self.assertEqual({(j['issue'], j['reason']) for j in res['held']},
                                 {('big-ram', 'machine headroom'), ('big-cpu', 'machine headroom')})

    def test_pending_non_vram_reserve_breach_blocks_zero_need_and_validates_keys(self):
        ctx = copy.deepcopy(self.snapshot)
        ctx['free']['disk'] = 6  # 1 over 5 reserve; pending disk=2 pushes projected free below reserve
        pending_disk = job('clone', 'implementation', checkout='wt1', isolated=True, disk=2, pending=True)
        res = allocate([job('zero-disk', disk=0)], ctx, [pending_disk], now=NOW)
        self.assertFalse(res['ready'])
        self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('zero-disk', 'machine headroom')])

        # Pending VRAM overcommit still must not hold CPU-only work.
        ctx = copy.deepcopy(self.snapshot)
        ctx['free']['vram'] = 1.75
        pending_gpu = job('render', vram=2, pending=True)
        res = allocate([job('gpu', vram=0.5), job('cpu-only', vram=0)], ctx, [pending_gpu], now=NOW)
        self.assertEqual([j['issue'] for j in res['ready']], ['cpu-only'])
        self.assertEqual([(j['issue'], j['reason']) for j in res['held']], [('gpu', 'machine headroom')])

        missing_disk = job('incomplete', pending=True)
        del missing_disk['disk']
        with self.assertRaises(ValueError):
            allocate([job('ok')], self.snapshot, [missing_disk], now=NOW)

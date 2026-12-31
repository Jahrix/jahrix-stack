import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import measure


def job(sha='a', start='10:00:00', end='10:02:01', label='windows-latest', result='success', runner='GitHub Actions 1', name='test'):
    return dict(head_sha=sha, workflow_name='CI', name=name, labels=[label], conclusion=result, runner_name=runner, event='push',
                started_at=f'2026-12-01T{start}Z', completed_at=f'2026-12-01T{end}Z')


def reply(name, at, *blocks, **usage):
    return json.dumps(dict(type='assistant', timestamp=f'2026-12-02T{at}Z', message=dict(id=name, content=list(blocks), usage=usage)))


class Ci(unittest.TestCase):
    def test_minutes_are_rounded_up_and_priced_by_system(self):
        found = measure.summarize_ci([job(), job('b', label='macos-15'), job('c', label='ubuntu-24.04')], True)
        self.assertEqual((found['minutes'], found['dollars']), (9, round(3 * (0.010 + 0.062 + 0.006), 3)))

    def test_only_a_repeat_after_a_pass_is_waste(self):
        jobs = [job(result='failure'), job(start='11:00:00', end='11:01:00'), job(start='12:00:00', end='12:01:00'),
                job(start='13:00:00', end='13:01:00', name='other')]
        found = measure.summarize_ci(jobs, True)
        self.assertEqual((found['jobs'], found['failed'], found['repeated_minutes']), (4, 1, 1))
        self.assertEqual([row['failed'] for row in found['by_job'].values()], [1, 0])

    def test_a_job_that_never_ran_and_a_public_one_cost_nothing(self):
        self.assertEqual(measure.summarize_ci([job(runner='')], True)['jobs'], 0)
        self.assertEqual(measure.summarize_ci([job()], False)['dollars'], 0)

    def test_every_page_of_runs_is_read_once(self):
        asked = []

        def gh(path):
            asked.append(path)
            if path == 'repos/o/r':
                return {'private': True}
            if '/jobs' in path:
                return {'total_count': 1, 'jobs': [job(sha=path)]}
            page = int(path.split('&page=')[1].split('&')[0])
            return {'total_count': 3, 'workflow_runs': [{'id': page * 10 + i, 'event': 'push'} for i in range(2 if page == 1 else 1)]}
        self.addCleanup(setattr, measure, 'gh', measure.gh)
        measure.gh = gh
        found = measure.ci('o/r', '2026-12-01')
        self.assertEqual((found['runs'], found['jobs'], len(asked)), (3, 3, 6))


class Work(unittest.TestCase):
    def test_a_reply_in_two_blocks_counts_its_tokens_once(self):
        tool = {'type': 'tool_use'}
        lines = [reply('m1', '10:00:00', tool, input_tokens=5, cache_read_input_tokens=100, output_tokens=7),
                 reply('m1', '10:00:10', tool, input_tokens=5, cache_read_input_tokens=100, output_tokens=7),
                 'not json', reply('m2', '12:00:00', output_tokens=1)]
        total, active, first = measure.read_session(lines)
        self.assertEqual((total['model_calls'], total['tool_calls'], total['output'], total['cached_read'], first), (2, 2, 8, 100, 105))
        self.assertEqual(active, 310)  # two idle hours count as five minutes

    def test_only_a_guard_counts_as_blocked(self):
        def result(text):
            return json.dumps(dict(type='user', timestamp='2026-12-02T10:00:00Z',
                                   message=dict(content=[dict(type='tool_result', is_error=True, content=text)])))
        total, _, _ = measure.read_session([result('PreToolUse:Bash hook error: no'), result('Exit code 1')])
        self.assertEqual(total['blocked'], 1)

    def test_sessions_are_chosen_by_text_and_date(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'p').mkdir()
            (root/'p/a.jsonl').write_text(json.dumps(dict(type='x', note='trial-1')) + '\n' + reply('m', '10:00:00', output_tokens=3))
            (root/'p/b.jsonl').write_text(reply('m', '10:00:00', output_tokens=50))
            self.assertEqual(measure.work('2026-12-01', 'trial-1', root)['output'], 3)
            (root/'p/c.jsonl').write_text(reply('m', '10:00:00') + '\n' + reply('n', '10:03:00'))
            everything = measure.work('2026-12-01', None, root)
            self.assertEqual((everything['sessions'], everything['active_minutes']), (3, 3.0))
            self.assertEqual(measure.work('2026-12-03', None, root)['sessions'], 0)

    def test_the_page_says_unknown_and_lists_the_jobs(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            measure.show({'pull_requests': None, 'landed': 0, 'by_job': {'CI / test': dict(jobs=2, minutes=5, failed=1, dollars=0.05)}})
        self.assertEqual(out.getvalue().splitlines(), ['  pull_requests: unknown', '  landed: 0', '       2 jobs      5 min   1 failed  $0.05  CI / test'])


if __name__ == '__main__':
    unittest.main()

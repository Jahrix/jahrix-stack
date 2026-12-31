"""What the engineering workflow costs and what comes out of it. Read-only. Unknown stays unknown, never zero.

  measure.py ci OWNER/REPO ... [--since 2026-12-01]     hosted minutes, dollars, failures and commits that were tested twice
  measure.py landed REPO_PATH ... [--since DATE]        changes that reached the trunk, by landing or pull request, and how long they took
  measure.py work [--since DATE] [--match TEXT]         Claude Code sessions: time, model calls, tool calls, tokens, guards that said no
Add --json for the numbers alone.
"""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import sys

# Dollars a minute, standard runners in a private repository. docs.github.com, Actions runner pricing, read 2026-12-31.
PRICE = {'linux': 0.006, 'windows': 0.010, 'macos': 0.062}
TOKENS = {'input_tokens': 'fresh', 'cache_creation_input_tokens': 'cached_new', 'cache_read_input_tokens': 'cached_read', 'output_tokens': 'output'}


def seconds(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def gh(path):
    done = subprocess.run(['gh', 'api', path], capture_output=True, text=True, encoding='utf-8')
    if done.returncode:
        raise SystemExit(f'gh api {path}: {done.stderr.strip()[:200]}')
    return json.loads(done.stdout)


def system(labels):
    text = ' '.join(labels).lower()
    return 'macos' if 'mac' in text else 'windows' if 'windows' in text else 'linux'


def summarize_ci(jobs, private):
    """GitHub rounds every job up to a whole minute. A commit's second run of a job that already passed bought nothing."""
    rows, passed, total = collections.defaultdict(lambda: [0, 0, 0, 0.0]), set(), collections.Counter()
    for job in sorted(jobs, key=lambda job: job['started_at'] or ''):
        if not job.get('runner_name') or not job.get('completed_at'):
            continue  # skipped, or never got a computer
        minutes = -(-(seconds(job['completed_at']) - seconds(job['started_at'])) // 60) or 1
        dollars = minutes * PRICE[system(job['labels'])] if private else 0.0
        key = (job['head_sha'], job['workflow_name'], job['name'])
        row = rows[f"{job['workflow_name']} / {job['name']} ({system(job['labels'])}, {job['event']})"]
        row[0] += 1
        row[1] += minutes
        row[2] += job['conclusion'] == 'failure'
        row[3] += dollars
        total.update(jobs=1, minutes=minutes, failed=job['conclusion'] == 'failure', dollars=dollars)
        if key in passed:
            total.update(repeated_minutes=minutes, repeated_dollars=dollars)
        if job['conclusion'] == 'success':
            passed.add(key)
    return {**{name: round(total[name], 3) for name in ('jobs', 'minutes', 'failed', 'dollars', 'repeated_minutes', 'repeated_dollars')},
            'by_job': {name: dict(zip(('jobs', 'minutes', 'failed', 'dollars'), (*row[:3], round(row[3], 3))))
                       for name, row in sorted(rows.items(), key=lambda item: (-item[1][3], -item[1][1]))}}


def ci(repo, since):
    private, runs = gh(f'repos/{repo}')['private'], []
    for page in range(1, 11):
        found = gh(f'repos/{repo}/actions/runs?per_page=100&page={page}&created=%3E%3D{since}')
        runs += found['workflow_runs']
        if len(runs) >= found['total_count'] or not found['workflow_runs']:
            break

    def jobs(run):
        found = []
        for page in range(1, 11):
            part = gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100&filter=all&page={page}")
            found += part['jobs']
            if len(found) >= part['total_count'] or not part['jobs']:
                break
        return [{**job, 'event': run['event']} for job in found]
    with ThreadPoolExecutor(8) as pool:
        found = [job for group in pool.map(jobs, runs) for job in group]
    return {'repo': repo, 'private': private, 'runs': len(runs), 'runs_not_read': max(0, found_total(repo, since) - len(runs)) if len(runs) >= 1000 else 0,
            **summarize_ci(found, private)}


def found_total(repo, since):
    return gh(f'repos/{repo}/actions/runs?per_page=1&created=%3E%3D{since}')['total_count']


def landed(path, since):
    """land.py writes one line for each landing. A pull request took from its opening to its merge."""
    def git(*args):
        return subprocess.run(['git', '-C', path, *args], capture_output=True, text=True, encoding='utf-8', check=True).stdout.strip()
    start = seconds(since + 'T00:00:00Z')
    log = Path(git('rev-parse', '--path-format=absolute', '--git-common-dir'))/'land/landed.jsonl'
    entries = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
    done = subprocess.run(['gh', 'pr', 'list', '--state', 'merged', '--limit', '500', '--search', f'merged:>={since}', '--json', 'createdAt,mergedAt'],
                          cwd=path, capture_output=True, text=True, encoding='utf-8')
    waits = [seconds(pr['mergedAt']) - seconds(pr['createdAt']) for pr in json.loads(done.stdout)] if done.returncode == 0 else None
    return {'repo': path, 'landed': sum(len(entry['branches']) for entry in entries if entry['at'] >= start),
            'pull_requests': None if waits is None else len(waits),
            'pull_request_minutes_median': round(statistics.median(waits) / 60, 1) if waits else None}


def read_session(lines, since=0):
    """One transcript. A model reply is stored once for each block it holds, so its tokens count once."""
    total, seen, times, first = collections.Counter(), set(), [], None
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or not entry.get('timestamp') or seconds(entry['timestamp']) < since:
            continue
        times.append(seconds(entry['timestamp']))
        message = entry.get('message') if isinstance(entry.get('message'), dict) else {}
        blocks = [block for block in message.get('content') or [] if isinstance(block, dict)] if not isinstance(message.get('content'), str) else []
        if entry.get('type') == 'assistant':
            total['tool_calls'] += sum(block.get('type') == 'tool_use' for block in blocks)
            if message.get('id') not in seen:
                seen.add(message.get('id'))
                usage = message.get('usage') or {}
                total['model_calls'] += 1
                for name, short in TOKENS.items():
                    total[short] += usage.get(name) or 0
                if first is None:
                    first = sum(usage.get(name) or 0 for name in TOKENS if name != 'output_tokens')
        for block in blocks:
            if block.get('type') == 'tool_result' and block.get('is_error') and 'hook error' in json.dumps(block.get('content'))[:200]:
                total['blocked'] += 1
    # Waiting for the user or for another agent is not work, so a gap counts for five minutes at most.
    active = sum(min(after - before, 300) for before, after in zip(times, times[1:]))
    return total, active, first


def work(since, match, root=None):
    root, start = root or Path.home()/'.claude/projects', seconds(since + 'T00:00:00Z')
    total, active, firsts, sessions = collections.Counter(), 0, [], 0
    for path in root.rglob('*.jsonl'):
        if path.stat().st_mtime < start:
            continue
        with path.open(encoding='utf-8', errors='replace') as file:
            lines = [line for _, line in zip(range(12), file)]
            if match and not any(match in line for line in lines):
                continue
            lines += file
        counted, spent, first = read_session(lines, start)
        if counted['model_calls']:
            sessions, active = sessions + 1, active + spent
            total += counted
            firsts.append(first)
    return {'since': since, 'match': match, 'sessions': sessions, 'active_minutes': round(active / 60, 1),
            'first_call_tokens_median': statistics.median(firsts) if firsts else None,
            **{name: total[name] for name in ('model_calls', 'tool_calls', 'blocked', *TOKENS.values())}}


def show(result):
    for name, value in result.items():
        if name == 'by_job':
            for job, row in list(value.items())[:8]:
                print(f"    {row['jobs']:4} jobs {row['minutes']:6.0f} min {row['failed']:3} failed  ${row['dollars']:.2f}  {job}")
        else:
            print(f'  {name}: {"unknown" if value is None else value}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('what', choices=['ci', 'landed', 'work'])
    parser.add_argument('names', nargs='*')
    month = datetime.now(timezone.utc).strftime('%Y-%m-01')
    parser.add_argument('--since', default=month)
    parser.add_argument('--match', help='only sessions whose first lines hold this text')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    if args.what != 'work' and not args.names:
        parser.error('name at least one repository')
    results = [work(args.since, args.match)] if args.what == 'work' else [{'ci': ci, 'landed': landed}[args.what](name, args.since) for name in args.names]
    if args.json:
        print(json.dumps(results, indent=1))
        return
    for result in results:
        print(f"{result.get('repo', 'sessions')} since {args.since}")
        show({name: value for name, value in result.items() if name not in ('repo', 'since')})


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()

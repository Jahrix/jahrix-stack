"""Read explicit Git roots without changing the index or storing filenames or remote URLs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit


def canonical(remote):
    """Match common SSH and HTTPS forms. Never serialize a local URL, userinfo or query."""
    remote = remote.strip()
    if re.match(r'^[A-Za-z]:[\\/]', remote):
        return None
    if '://' not in remote:
        m = re.fullmatch(r'(?:[^/@:]+@)?([a-zA-Z0-9.-]+):(.+)', remote)
        if not m:
            return None
        remote = 'ssh://' + m[1] + '/' + m[2]
    try:
        u = urlsplit(remote)
        if u.scheme not in ('https', 'ssh', 'git', 'http') or not u.hostname:
            return None
        host = u.hostname.lower()
        if u.port and u.port != {'https': 443, 'ssh': 22, 'http': 80, 'git': 9418}[u.scheme]:
            host += ':' + str(u.port)
    except ValueError:
        return None
    path = u.path.strip('/').removesuffix('.git')
    if not re.fullmatch(r'[\w.-]+(?:/[\w.-]+)+', path):
        return None
    return host + '/' + (path.lower() if host == 'github.com' else path)


def inspect(root, tracked_only):
    row = {'path': str(root)}
    if not (root / '.git').exists():
        return dict(row, error='missing .git at supplied root')

    def git(*args):
        return subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                               '-C', str(root), *args], capture_output=True, timeout=30,
                              env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_LAZY_FETCH': '1',
                                   'GIT_LFS_SKIP_SMUDGE': '1'})

    try:
        status = git('status', '--porcelain=v2', '--branch', '-z',
                     '-uno' if tracked_only else '-unormal', '--ignore-submodules=all')
        if status.returncode:
            return dict(row, error='Git status failed', code=status.returncode)
        meta = {}
        tracked = untracked = 0
        chunks = iter(status.stdout.split(b'\0'))
        for line in chunks:
            if line.startswith(b'# branch.'):
                key, _, value = line[9:].partition(b' ')
                meta[key.decode('ascii')] = value.decode('utf-8', 'replace')
            elif line.startswith(b'? '):
                untracked += 1
            elif line.startswith((b'1 ', b'2 ', b'u ')):
                tracked += 1
                if line.startswith(b'2 '):
                    next(chunks, None)
        if 'oid' not in meta or 'head' not in meta:
            return dict(row, error='missing revision information')
        project = canonical(git('config', '--get', 'remote.origin.url').stdout.decode('utf-8', 'replace'))
        if not project:
            common = git('rev-parse', '--path-format=absolute', '--git-common-dir')
            if common.returncode:
                return dict(row, error='missing local repository identity')
            project = 'local:' + os.path.normcase(os.fsdecode(common.stdout.strip()))
        return dict(row, project=project, head=meta['oid'], branch=meta['head'],
                    upstream=meta.get('upstream'), divergence=meta.get('ab'), tracked=tracked,
                    untracked=None if tracked_only else untracked,
                    handoff=(root / 'HANDOFF.md').is_file())
    except subprocess.TimeoutExpired:
        return dict(row, error='Git timed out')
    except OSError as e:
        return dict(row, error=type(e).__name__)


def scan(roots, workers=2, tracked_only=False):
    paths = sorted({Path(x).expanduser().resolve() for x in roots})
    with ThreadPoolExecutor(max_workers=max(1, min(4, workers))) as pool:
        return list(pool.map(lambda p: inspect(p, tracked_only), paths))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='Local JSON file with roots array')
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=2)
    parser.add_argument('--tracked-only', action='store_true')
    args = parser.parse_args()
    roots = json.loads(args.manifest.read_text(encoding='utf-8-sig'))['roots']
    if not isinstance(roots, list) or not roots or not all(isinstance(r, str) and r.strip() for r in roots):
        parser.error('supply explicit nonempty project paths')
    start = time.perf_counter()
    rows = scan(roots, args.workers, args.tracked_only)
    print(json.dumps({'seconds': round(time.perf_counter()-start, 3), 'checkouts': rows}, indent=2))
    raise SystemExit(1 if any('error' in row for row in rows) else 0)

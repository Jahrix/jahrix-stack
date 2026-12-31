"""Land reviewed branches on a repository's trunk without pull requests. One writer, the exact commit is tested, closed on any doubt.

  land.py verdict REPO BRANCH PASS|FAIL --builder WHO --reviewer WHO --evidence FILE
  land.py run REPO BRANCH [BRANCH ...] [--push] [--bootstrap]

The gate is .agents/land.json as it stands on the trunk, so a branch cannot loosen the gate it has to pass:
  {"trunk": "main", "core": [".github/*"], "gate": [{"run": ["npm", "test"], "count": "pass (\\d+)", "min": 11, "cwd": "web"}]}
"count" finds how many tests ran. A step that ran fewer than "min" fails, so a gate that did nothing is never green.
"""
import argparse
from contextlib import contextmanager
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

CONFIG = '.agents/land.json'
BATCH = 3
ALWAYS_CORE = (CONFIG, '.github/*')


class Refused(Exception):
    """Nothing was pushed, and this says why."""


def git(repo, *args, check=True):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if check and done.returncode:
        raise Refused(f'git {args[0]}: {(done.stderr or done.stdout).strip()[-400:]}')
    return done.stdout.strip() if check else done


def state(repo):
    folder = Path(git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir')) / 'land'
    folder.mkdir(exist_ok=True)
    return folder


def parse_config(raw):
    try:
        config = json.loads(raw)
        trunk, steps, core = config['trunk'], config['gate'], config.get('core', [])
        ok = (set(config) <= {'trunk', 'gate', 'core'} and isinstance(trunk, str) and trunk and isinstance(steps, list)
              and isinstance(core, list) and all(isinstance(p, str) for p in core))
        for step in steps:
            ok = ok and set(step) <= {'run', 'count', 'min', 'cwd', 'timeout'} and bool(step['run'])
            ok = ok and all(isinstance(word, str) for word in step['run']) and ('count' in step) == ('min' in step)
            if 'count' in step:
                ok = ok and re.compile(step['count']).groups == 1 and type(step['min']) is int and step['min'] > 0
    except (KeyError, TypeError, ValueError, re.error) as error:
        raise Refused(f'{CONFIG} is not usable: {error!r}') from error
    if not ok or not any('count' in step for step in steps):
        raise Refused(f'{CONFIG} is not usable: it needs a trunk and at least one step that counts its tests')
    return config


@contextmanager
def only_writer(folder):
    lock = folder / 'lock'
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Refused(f'another landing is running or was cut off: {lock} says {lock.read_text()!r}') from None
    try:
        os.write(handle, f'pid {os.getpid()}'.encode())
        os.close(handle)
        yield
    finally:
        lock.unlink()


def run_step(tree, step, log):
    program = shutil.which(step['run'][0])
    if not program:
        return f'{step["run"][0]} is not installed'
    started = time.monotonic()
    group = {} if os.name == 'nt' else {'start_new_session': True}
    with subprocess.Popen([program, *step['run'][1:]], cwd=tree / step.get('cwd', '.'), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **group) as child:
        try:
            output = child.communicate(timeout=step.get('timeout', 1800))[0]
        except subprocess.TimeoutExpired:
            stop(child)
            return f'{" ".join(step["run"])} took longer than {step.get("timeout", 1800)} s'
    text = output.decode('utf-8', 'replace')
    log.write(f'$ {" ".join(step["run"])}\n{text}\nexit={child.returncode} {time.monotonic() - started:.1f}s\n')
    if child.returncode:
        return f'{" ".join(step["run"])} failed with {child.returncode}'
    if 'count' in step:
        ran = sum(int(number) for number in re.findall(step['count'], text))
        if ran < step['min']:
            return f'{" ".join(step["run"])} ran {ran} tests, at least {step["min"]} expected'
    return None


def stop(child):
    """Ends the step and everything it started."""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(child.pid)], capture_output=True)
    else:
        os.killpg(child.pid, 9)
    child.wait()


class Landing:
    def __init__(self, repo, remote, push, bootstrap):
        self.repo, self.remote, self.push, self.bootstrap = Path(repo).resolve(), remote, push, bootstrap
        self.folder = state(self.repo)
        self.landed, self.bounced = [], []
        self.config = self.trunk = None

    def refresh(self):
        """Reads the trunk and its gate as they are on the remote now."""
        name = self.config['trunk'] if self.config else self.default_branch()
        git(self.repo, 'fetch', '-q', self.remote, f'refs/heads/{name}')
        self.trunk = git(self.repo, 'rev-parse', 'FETCH_HEAD')
        return name

    def default_branch(self):
        head = git(self.repo, 'ls-remote', '--symref', self.remote, 'HEAD')
        found = re.match(r'ref: refs/heads/(\S+)\s+HEAD', head)
        if not found:
            raise Refused('the remote does not name its trunk')
        return found[1]

    def load(self, first):
        name = self.refresh()
        shown = git(self.repo, 'show', f'{self.trunk}:{CONFIG}', check=False)
        if shown.returncode and not self.bootstrap:
            raise Refused(f'the trunk has no {CONFIG}; land one first with --bootstrap')
        if not shown.returncode and self.bootstrap:
            raise Refused(f'the trunk already has {CONFIG}; --bootstrap would let a branch choose its own gate')
        self.config = parse_config(git(self.repo, 'show', f'{first}:{CONFIG}') if shown.returncode else shown.stdout)
        if self.config['trunk'] != name:
            raise Refused(f'{CONFIG} names {self.config["trunk"]}, the remote\'s trunk is {name}')

    def reviewed(self, branch):
        tip = git(self.repo, 'rev-parse', '--verify', f'{branch}^{{commit}}')
        file = self.folder / f'verdict-{tip}.json'
        if not file.exists():
            raise Refused(f'{branch}: nobody has reviewed {tip[:9]}')
        verdict = json.loads(file.read_text(encoding='utf-8'))
        if verdict['result'] != 'PASS':
            raise Refused(f'{branch}: the review of {tip[:9]} says {verdict["result"]}')
        return tip

    def is_core(self, tip):
        files = git(self.repo, 'diff', '--name-only', f'{self.trunk}...{tip}').splitlines()
        return any(fnmatchcase(file, pattern) for file in files for pattern in (*ALWAYS_CORE, *self.config.get('core', [])))

    def batches(self, items):
        batch = []
        for item in items:
            if self.is_core(item[1]):
                if batch:
                    yield batch
                yield [item]
                batch = []
            else:
                batch.append(item)
                if len(batch) == BATCH:
                    yield batch
                    batch = []
        if batch:
            yield batch

    def land(self, batch):
        """Lands the batch, or halves it until the branch at fault is alone and goes back."""
        with tempfile.TemporaryDirectory(prefix='land-', ignore_cleanup_errors=True) as temp:
            tree = Path(temp) / 'tree'
            git(self.repo, 'worktree', 'add', '-q', '--detach', str(tree), self.trunk)
            try:
                kept = self.stack(tree, batch)
                if not kept:
                    return
                commit = git(tree, 'rev-parse', 'HEAD')
                problem = self.gate(tree, commit)
            finally:
                git(self.repo, 'worktree', 'remove', '--force', str(tree), check=False)
        if problem is None:
            self.publish(kept, commit)
        elif len(kept) == 1:
            self.bounced.append((kept[0][0], problem))
        else:
            middle = len(kept) // 2
            self.land(kept[:middle])
            self.land(kept[middle:])

    def stack(self, tree, batch):
        """Replays each branch's commits on top of the last. Every commit stays, merge commits do not."""
        kept, top = [], self.trunk
        for branch, tip in batch:
            git(tree, 'checkout', '-q', '--detach', tip)
            if git(tree, 'rebase', '-q', top, check=False).returncode:
                git(tree, 'rebase', '--abort', check=False)
                self.bounced.append((branch, 'conflicts with the trunk or with a branch before it'))
                continue
            now = git(tree, 'rev-parse', 'HEAD')
            if now == top:
                self.bounced.append((branch, 'nothing in it is new to the trunk'))
                continue
            kept.append((branch, tip))
            top = now
        git(tree, 'checkout', '-q', '--detach', top)
        return kept

    def gate(self, tree, commit):
        with (self.folder / f'gate-{commit[:12]}.log').open('a', encoding='utf-8') as log:
            for step in self.config['gate']:
                problem = run_step(tree, step, log)
                if problem:
                    return problem
        if git(tree, 'rev-parse', 'HEAD') != commit or git(tree, 'status', '--porcelain', '--untracked-files=no'):
            return 'the gate changed the files it was testing'
        return None

    def publish(self, batch, commit):
        names = [branch for branch, _ in batch]
        if not self.push:
            self.landed.append((names, commit, 'would land'))
            self.trunk = commit
            return
        # Without force: if anyone moved the trunk meanwhile, git refuses and nothing untested lands.
        git(self.repo, 'push', '-q', self.remote, f'{commit}:refs/heads/{self.config["trunk"]}')
        if git(self.repo, 'ls-remote', self.remote, f'refs/heads/{self.config["trunk"]}').split('\t')[0] != commit:
            raise Refused(f'the trunk is not at {commit[:9]} after the push; look before landing more')
        self.landed.append((names, commit, 'landed'))
        self.trunk = commit
        with (self.folder / 'landed.jsonl').open('a', encoding='utf-8') as file:
            file.write(json.dumps({'at': int(time.time()), 'commit': commit, 'branches': batch}) + '\n')

    def run(self, branches):
        with only_writer(self.folder):
            items = [(branch, self.reviewed(branch)) for branch in branches]
            if self.bootstrap and len(items) != 1:
                raise Refused('--bootstrap lands one branch')
            self.load(items[0][1])
            for batch in list(self.batches(items)):
                self.land(batch)


def record(args):
    if args.builder.strip().lower() == args.reviewer.strip().lower():
        raise Refused('the builder cannot review their own work')
    lines = Path(args.evidence).read_text(encoding='utf-8-sig').splitlines()
    evidence = [line for line in lines if re.match(r'- .{12,}', line)]
    if not evidence:
        raise Refused('the evidence needs "- " lines that name what the reviewer checked')
    tip = git(args.repo, 'rev-parse', '--verify', f'{args.branch}^{{commit}}')
    (state(args.repo) / f'verdict-{tip}.json').write_text(json.dumps(
        {'result': args.result, 'builder': args.builder, 'reviewer': args.reviewer, 'evidence': evidence}, indent=1), encoding='utf-8')
    print(f'{args.result} recorded for {tip[:9]}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest='action', required=True)
    verdict = actions.add_parser('verdict')
    verdict.add_argument('repo')
    verdict.add_argument('branch')
    verdict.add_argument('result', choices=['PASS', 'FAIL'])
    for name in ('--builder', '--reviewer', '--evidence'):
        verdict.add_argument(name, required=True)
    run = actions.add_parser('run')
    run.add_argument('repo')
    run.add_argument('branches', nargs='+')
    run.add_argument('--remote', default='origin')
    run.add_argument('--push', action='store_true', help='without it, everything runs and nothing is pushed')
    run.add_argument('--bootstrap', action='store_true', help=f'land the first {CONFIG}')
    args = parser.parse_args(argv)
    landing = None
    try:
        if args.action == 'verdict':
            record(args)
            return 0
        landing = Landing(args.repo, args.remote, args.push, args.bootstrap)
        landing.run(args.branches)
    except Refused as reason:
        print(f'refused: {reason}', file=sys.stderr)
        return 2
    finally:
        for names, commit, how in landing.landed if landing else ():
            print(f'{how}: {", ".join(names)} at {commit[:9]}')
        for branch, why in landing.bounced if landing else ():
            print(f'sent back: {branch}: {why}')
    return 1 if landing.bounced else 0


if __name__ == '__main__':
    sys.exit(main())

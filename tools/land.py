"""Land branches on a repository's trunk without pull requests. One writer, the exact commit is tested, closed on any doubt.

A branch needs no reviewer when it proves itself: it leaves the core and existing tests alone, and its tests catch every bug that
plant.py puts into its new lines. Anything else needs a PASS from somebody other than the builder.

  land.py verdict REPO BRANCH PASS|FAIL --builder WHO --reviewer WHO --evidence FILE
  land.py run REPO BRANCH [BRANCH ...] [--push] [--bootstrap]

The gate is .agents/land.json as it stands on the trunk, so a branch cannot loosen the gate it has to pass:
  {"trunk": "main", "core": [".github/*"], "gate": [{"run": ["npm", "test"], "count": "pass (\\d+)", "min": 11, "cwd": "web"}],
   "tests": ["tests/*"], "plant": [{"files": ["src/*.ts"], "run": ["npm", "test"], "cwd": "web", "invalid": "error TS"}]}
"count" finds how many tests ran. A step that ran fewer than "min" fails, so a gate that did nothing is never green.
The gate runs the branch's own code, which could print any number. Whether tests were removed or faked is for the reviewer to see.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import plant

CONFIG = '.agents/land.json'
BATCH = 3
ALWAYS_CORE = (CONFIG, '.github/*')
WORDS = ('*.md', '*.txt', '*.png', '*.jpg')  # nothing in them runs


class Refused(Exception):
    """Nothing was pushed, and this says why."""


# Replaying commits must not depend on the owner's signing key or commit hooks. A push still runs their hook.
PLAIN = ('-c', 'commit.gpgsign=false', '-c', f'core.hooksPath={os.devnull}')


def git(repo, *args, check=True, config=()):
    done = subprocess.run(['git', '-C', str(repo), *config, *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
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
        tests, plants = config.get('tests', []), config.get('plant', [])
        ok = (set(config) <= {'trunk', 'gate', 'core', 'tests', 'plant'} and isinstance(trunk, str) and trunk and isinstance(steps, list)
              and isinstance(core, list) and isinstance(tests, list) and all(isinstance(p, str) for p in (*core, *tests)))
        for rule in plants:
            ok = ok and {'files', 'run'} <= set(rule) <= {'files', 'run', 'cwd', 'invalid', 'most', 'timeout'} and bool(rule['files'])
            ok = ok and all(isinstance(word, str) for word in (*rule['files'], *rule['run'])) and re.compile(rule.get('invalid', '')) is not None
        for step in steps:
            ok = ok and set(step) <= {'run', 'count', 'min', 'cwd', 'timeout'} and bool(step['run'])
            ok = ok and all(isinstance(word, str) for word in step['run']) and ('count' in step) == ('min' in step)
            ok = ok and isinstance(step.get('cwd', '.'), str) and type(step.get('timeout', 1)) is int and step.get('timeout', 1) > 0
            if 'count' in step:
                ok = ok and re.compile(step['count']).groups == 1 and type(step['min']) is int and step['min'] > 0
    except (KeyError, TypeError, ValueError, re.error) as error:
        raise Refused(f'{CONFIG} is not usable: {error!r}') from error
    if not ok or not any('count' in step for step in steps):
        raise Refused(f'{CONFIG} is not usable: it needs a trunk and at least one step that counts its tests')
    return config


@contextmanager
def only_writer(folder):
    """The system holds this lock, so it ends with the process, also after a crash or a power cut."""
    with (folder / 'lock').open('a+b') as file:
        try:
            if os.name == 'nt':
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused('another landing is running') from None
        yield


def program(name, folder):
    """A path is the repository's own program. A plain name comes from PATH, never from whatever folder this was started in."""
    if '/' in name or '\\' in name:
        return shutil.which(str((folder / name).resolve()))
    os.environ['NoDefaultCurrentDirectoryInExePath'] = '1'
    return shutil.which(name)


def run_step(tree, step, log, counts=None):
    """Output goes to the file itself, so a process the step leaves behind can't hold the gate up."""
    folder, words, limit = tree / step.get('cwd', '.'), ' '.join(step['run']), step.get('timeout', 1800)
    found = program(step['run'][0], folder)
    if not found:
        return f'{step["run"][0]} is not installed'
    with log.open('ab') as file:
        file.write(f'$ {words}\n'.encode())
        file.flush()
        start = file.tell()
        child = subprocess.Popen([found, *step['run'][1:]], cwd=folder, stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT,
                                 start_new_session=os.name != 'nt')
        try:
            code = child.wait(limit)
        except subprocess.TimeoutExpired:
            stop(child)
            return f'{words} took longer than {limit} s'
    if code:
        return f'{words} failed with {code}'
    if 'count' in step:
        with log.open('rb') as file:
            file.seek(start)
            text = file.read().decode('utf-8', 'replace')
        ran = sum(int(number) for number in re.findall(step['count'], text) if number.isdecimal())
        if ran < step['min']:
            return f'{words} ran {ran} tests, at least {step["min"]} expected'
        if counts is not None:
            counts.append(ran)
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
        self.landed, self.bounced, self.passed = [], [], set()
        self.config = self.trunk = self.name = None

    def refresh(self):
        """Reads the trunk as it is on the remote now."""
        head = git(self.repo, 'ls-remote', '--symref', self.remote, 'HEAD')
        found = re.match(r'ref: refs/heads/(\S+)\s+HEAD', head)
        if not found:
            raise Refused('the remote does not name its trunk')
        git(self.repo, 'fetch', '-q', self.remote, f'refs/heads/{found[1]}')
        self.name, self.trunk = found[1], git(self.repo, 'rev-parse', 'FETCH_HEAD')

    def load(self, first=None):
        """The gate as the trunk has it now. Read again after every landing, because a landing may have changed it."""
        shown = git(self.repo, 'show', f'{self.trunk}:{CONFIG}', check=False)
        if shown.returncode and not first:
            raise Refused(f'the trunk has no {CONFIG}; land one first with --bootstrap')
        if not shown.returncode and first:
            raise Refused(f'the trunk already has {CONFIG}; --bootstrap would let a branch choose its own gate')
        self.config = parse_config(git(self.repo, 'show', f'{first}:{CONFIG}') if first else shown.stdout)
        if self.config['trunk'] != self.name:
            raise Refused(f'{CONFIG} names {self.config["trunk"]}, the remote\'s trunk is {self.name}')

    def reviewed(self, branch):
        tip = git(self.repo, 'rev-parse', '--verify', f'{branch}^{{commit}}')
        file = self.folder / f'verdict-{tip}.json'
        if not file.exists():
            return tip
        try:
            result = json.loads(file.read_text(encoding='utf-8'))['result']
        except (KeyError, TypeError, ValueError):
            result = 'nothing readable'
        if result != 'PASS':
            raise Refused(f'{branch}: the review of {tip[:9]} says {result}')
        self.passed.add(tip)
        return tip

    def touches_core(self, files):
        return any(plant.matching(file, (*ALWAYS_CORE, *self.config.get('core', []))) for file in files)

    def is_core(self, tip):
        return self.touches_core(plant.changed(self.repo, git(self.repo, 'merge-base', self.trunk, tip), tip))

    def needs_review(self, base, tip):
        """Why these changes can't prove themselves, or None."""
        files = plant.changed(self.repo, base, tip)
        if self.touches_core(files):
            return 'it touches the core'
        rules = [pattern for rule in self.config.get('plant', []) for pattern in rule['files']]
        for file, how in files.items():
            if plant.matching(file, self.config.get('tests', [])):
                if how != 'added':
                    return f'it changes an existing test, {file}. New tests go in a new file'
            elif plant.matching(file, WORDS):
                continue
            elif how not in ('added', 'edited'):
                return f'{file} {how}'
            elif not plant.matching(file, rules):
                return f'no planted bug can test {file}'
        return None

    def next_batch(self, waiting):
        """Up to BATCH branches from the front. One that touches the core, or has to prove itself, goes alone."""
        alone = [tip not in self.passed or self.is_core(tip) for _, tip in waiting[:BATCH]]
        return waiting[:1] if alone[0] else waiting[:(alone + [True]).index(True)]

    def land(self, batch):
        """Lands the batch, or halves it until the branch at fault is alone and goes back."""
        with tempfile.TemporaryDirectory(prefix='land-', ignore_cleanup_errors=True) as temp:
            tree = Path(temp) / 'tree'
            git(self.repo, 'worktree', 'add', '-q', '--detach', str(tree), self.trunk)
            try:
                kept, later = self.stack(tree, batch)
                commit = git(tree, 'rev-parse', 'HEAD')
                problem = self.gate(tree, commit) if kept else None
                if kept and not problem and kept[0][1] not in self.passed:
                    problem = self.prove(tree, commit)
            finally:
                git(self.repo, 'worktree', 'remove', '--force', str(tree), check=False)
        if not kept:
            pass
        elif problem is None:
            self.publish(kept, commit)
        elif len(kept) == 1:
            self.bounced.append((kept[0][0], problem))
        else:
            middle = len(kept) // 2
            self.land(kept[:middle])
            self.land(kept[middle:])
        for item in later:
            self.land([item])

    def stack(self, tree, batch):
        """Replays each branch's commits on top of the last. One that clashes with a branch before it, or repeats it, gets a turn of its own."""
        kept, later, top = [], [], self.trunk
        for branch, tip in batch:
            git(tree, 'checkout', '-q', '--detach', tip, config=PLAIN)
            clash = git(tree, 'rebase', '-q', top, check=False, config=PLAIN).returncode
            if clash:
                git(tree, 'rebase', '--abort', check=False, config=PLAIN)
            now = git(tree, 'rev-parse', 'HEAD')
            if clash or now == top:
                if kept:
                    later.append((branch, tip))
                else:
                    self.bounced.append((branch, 'conflicts with the trunk' if clash else 'nothing in it is new to the trunk'))
                continue
            kept.append((branch, tip))
            top = now
        git(tree, 'checkout', '-q', '--detach', top, config=PLAIN)
        return kept, later

    def gate(self, tree, commit):
        if (tree / '.gitmodules').exists():
            git(tree, 'submodule', 'update', '-q', '--init', '--recursive')
        counts = []
        for number, step in enumerate(self.config['gate'], 1):
            # A log for each step and run: nothing left over from another one can add to its count.
            log = Path(tempfile.mkstemp(dir=self.folder, prefix=f'gate-{commit[:12]}-{number}-', suffix='.log')[1])
            problem = run_step(tree, step, log, counts)
            if problem:
                return problem
        if git(tree, 'rev-parse', 'HEAD') != commit or git(tree, 'status', '--porcelain', '--untracked-files=no'):
            return 'the gate changed the files it was testing'
        self.count_file(commit).write_text(json.dumps(counts), encoding='utf-8')
        return None

    def count_file(self, commit):
        """Numbers only compare when the same gate counted them, so its steps are part of the name."""
        steps = hashlib.sha256(json.dumps(self.config['gate'], sort_keys=True).encode()).hexdigest()[:12]
        return self.folder / f'counts-{commit}-{steps}.json'

    def counts(self, tree, commit):
        """How many tests each suite ran on a commit. Runs them if nobody has."""
        file = self.count_file(commit)
        if not file.exists():
            back = git(tree, 'rev-parse', 'HEAD')
            git(tree, 'checkout', '-q', '--detach', commit, config=PLAIN)
            problem = self.gate(tree, commit)
            git(tree, 'checkout', '-q', '--detach', back, config=PLAIN)
            if problem:
                raise Refused(f'the trunk fails its own gate at {commit[:9]}: {problem}')
        return json.loads(file.read_text(encoding='utf-8'))

    def prove(self, tree, commit):
        """Bugs in the new lines, one at a time. The tests have to notice each of them."""
        def run(words, rule):
            log = Path(tempfile.mkstemp(dir=self.folder, prefix=f'plant-{commit[:12]}-', suffix='.log')[1])
            problem = run_step(tree, {**{key: rule[key] for key in ('cwd', 'timeout') if key in rule}, 'run': words}, log)
            return problem, log.read_text(encoding='utf-8', errors='replace')
        # Replaying can change what a branch does, so the question is asked again of what would really land.
        reason = self.needs_review(self.trunk, commit)
        if reason:
            return f'nobody has reviewed it, and on the trunk {reason}'
        # Tests can also live beside the code, or be switched off from somewhere else. Either way fewer of them run.
        before, now = self.counts(tree, self.trunk), self.counts(tree, commit)
        if any(new < old for old, new in zip(before, now)):
            return f'nobody has reviewed it, and it runs fewer tests than the trunk: {now} instead of {before}'
        aside = (*WORDS, *self.config.get('tests', []))
        lines = {file: [at + i for at, new in plant.added(self.repo, self.trunk, commit, file) for i in range(len(new))]
                 for file in plant.changed(self.repo, self.trunk, commit) if not plant.matching(file, aside)}
        # A file that only loses lines has nothing to plant in. The suites have answered for it.
        lines = {file: at for file, at in lines.items() if at}
        caught, faults = plant.plant(tree, lines, self.config.get('plant', []), commit, run,
                                     lambda file: plant.original(self.repo, self.trunk, file))
        if faults:
            return f'its tests catch {caught} planted bugs, but not all. Test these, or have it reviewed:\n  ' + '\n  '.join(faults)
        return None

    def publish(self, batch, commit):
        names = [branch for branch, _ in batch]
        if not self.push:
            self.landed.append((names, commit, 'would land'))
            self.trunk = commit
            return
        # The lease names the commit this was built on: if the trunk moved at all, forward or back, git refuses.
        where = f'refs/heads/{self.name}'
        # The pre-push guard lets exactly this commit through, and only while the lock is held.
        pass_ = self.folder / 'publishing'
        pass_.write_text(commit, encoding='utf-8')
        try:
            git(self.repo, 'push', '-q', f'--force-with-lease={where}:{self.trunk}', self.remote, f'{commit}:{where}')
        finally:
            pass_.unlink()
        if git(self.repo, 'ls-remote', self.remote, where).split('\t')[0] != commit:
            raise Refused(f'the trunk is not at {commit[:9]} after the push; look before landing more')
        self.landed.append((names, commit, 'landed'))
        self.trunk = commit
        with (self.folder / 'landed.jsonl').open('a', encoding='utf-8') as file:
            file.write(json.dumps({'at': int(time.time()), 'commit': commit, 'branches': batch}) + '\n')

    def bring_copies(self):
        """A checkout on the trunk that stays behind still runs the old code, and he sees "still broken". Unfinished work is never touched."""
        for block in git(self.repo, 'worktree', 'list', '--porcelain').split('\n\n'):
            lines = block.splitlines()
            if f'branch refs/heads/{self.name}' not in lines or f'HEAD {self.trunk}' in lines:
                continue
            path = lines[0].removeprefix('worktree ')
            why = 'it has unfinished changes'
            dirty = git(path, 'status', '--porcelain', '--untracked-files=no', check=False)
            if not dirty.returncode and not dirty.stdout.strip():
                moved = git(path, 'merge', '-q', '--ff-only', '--no-overwrite-ignore', self.trunk, check=False, config=PLAIN)
                why = moved.returncode and ((moved.stderr or moved.stdout).strip().splitlines() or ['git would not move it'])[0]
            print(f'STILL THE OLD CODE: {path}: {why}' if why else f'up to date: {path}')

    def run(self, branches):
        with only_writer(self.folder):
            git(self.repo, 'worktree', 'prune')
            items = [(branch, self.reviewed(branch)) for branch in branches]
            if self.bootstrap and len(items) != 1:
                raise Refused('--bootstrap lands one branch')
            self.refresh()
            for branch, tip in items:
                if git(self.repo, 'rev-list', '--merges', f'{self.trunk}..{tip}'):
                    raise Refused(f'{branch} has a merge commit, which replaying would drop; make it a straight line, then review it again')
            self.load(items[0][1] if self.bootstrap else None)
            while items:
                if self.landed:
                    self.load()
                tip = items[0][1]
                reason = None if tip in self.passed or self.bootstrap else self.needs_review(git(self.repo, 'merge-base', self.trunk, tip), tip)
                if reason or self.bootstrap and tip not in self.passed:
                    self.bounced.append((items.pop(0)[0], f'nobody has reviewed {tip[:9]}, and {reason or "it brings its own gate"}'))
                    continue
                batch = self.next_batch(items)
                self.land(batch)
                items = items[len(batch):]


def record(args):
    if len({args.builder.strip().lower(), args.reviewer.strip().lower(), ''}) < 3:
        raise Refused('name a builder and a different reviewer; nobody reviews their own work')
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
        if landing and landing.push and landing.landed:
            landing.bring_copies()
        for branch, why in landing.bounced if landing else ():
            print(f'sent back: {branch}: {why}')
    return 1 if landing.bounced else 0


if __name__ == '__main__':
    sys.exit(main())

"""Local evidence for one Jahrixstack outcome. No daemon, shell evaluation or agent calls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
RISK = re.compile(r'\b(auth(?:entication|orization)?|oauth|tokens?|sessions?|security|credentials?|secrets?|billing|payments?|permissions?|migration\w*|deploy\w*|concurren\w*|race|locking|data loss|server|ci|dependencies|workflows?|hooks?)\b')
VISIBLE = re.compile(r'\b(ui|ux|visual|layout|styling|colors?|button|dialog|screen|render\w*|dashboard|animation|page|css|html|svg|jsx|tsx|vue|svelte|scss|swiftui|png)\b')
LARGE = re.compile(r'\b(architect\w*|redesign|refactor|migrate|multi[- ]?module|cross[- ]?platform|integration|overhaul)\b')
BUG = re.compile(r"\b(bug|fix|broken|crash\w*|regress\w*|fails?|failing|stale|incorrect|still|doesn.t work)\b")
LOCKS = {'package.json', 'package-lock.json', 'bun.lock', 'pnpm-lock.yaml', 'Cargo.lock',
         'requirements.txt', 'pyproject.toml', 'build.gradle', 'build.gradle.kts', '.env'}


def route(goal, paths=()):
    names = [Path(p).name for p in paths]
    words = re.sub(r'([a-z])([A-Z])', r'\1 \2', ' '.join([goal, *paths])).lower().replace('_', ' ')
    risk = bool(RISK.search(words) or LOCKS.intersection(names))
    deep = risk or bool(LARGE.search(words)) or len(paths) >= 8
    bug = bool(BUG.search(goal.lower()))
    visible = bool(VISIBLE.search(words))
    steps = []
    if bug:
        steps.append('investigate-first')
    if deep:
        steps.extend(['trace boundaries and alternatives', 'challenge'])
    if visible:
        steps.append('quality-loop')
    steps.append('focused proof')
    return dict(depth='substantial' if deep else 'focused', sensitive=risk,
                visible=visible, reproduce=bug, steps=steps)


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', *args], stderr=subprocess.PIPE)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(131072), b''):
            h.update(chunk)
    return h.hexdigest()


def snapshot():
    """Only inspect dirty paths. Include the index, modes, deletions and untracked bytes."""
    head = git('rev-parse', '--verify', '--quiet', 'HEAD') if git('rev-parse', '--revs-only', 'HEAD').strip() else b''
    changes = git('status', '--porcelain=v1', '--no-renames', '-z', '-uall', '--ignore-submodules=none')
    h = hashlib.sha256(head + changes + git('diff', '--cached', '--raw', '--no-abbrev', '--no-renames', '-z'))
    paths = []
    for entry in changes.split(b'\0'):
        if not entry:
            continue
        path = Path(os.fsdecode(entry[3:]))
        paths.append(str(path))
        if b'U' in entry[:2] or entry[:2] in (b'AA', b'DD'):
            raise ValueError('Unresolved merge. Resolve it before scoring proof.')
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            h.update(b'missing')
            continue
        h.update(str(stat.S_IFMT(mode)).encode())
        if stat.S_ISLNK(mode):
            h.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
        elif stat.S_ISREG(mode):
            h.update(bytes([bool(mode & 0o111)]))
            h.update(file_hash(path).encode())
        else:
            raise ValueError('Changed submodule or special file needs dedicated verification.')
    return head.decode().strip(), h.hexdigest(), paths


def require(ok, why):
    if not ok:
        raise ValueError(why)


def pending(s, tree):
    needs = []
    if s.get('pass') != tree:
        needs.append('check')
    if any(v >= 2 for v in s['failures'].values()) and s.get('regression') != tree:
        needs.append('regression')
    if s['route']['visible']:
        if s.get('capture') != tree or any(not Path(p).is_file() or file_hash(Path(p)) != sha
                                           for p, sha in s.get('images', {}).items()):
            needs.append('capture')
        elif not s.get('inspection'):
            needs.append('inspect')
    if s['route']['depth'] == 'substantial' or s['independent']:
        if s.get('challenge') != tree:
            needs.append('challenge')
        elif s['independent'] and s.get('review') != tree:
            needs.append('independent review')
    return needs


def parser():
    p = argparse.ArgumentParser()
    p.add_argument('--task', default='active', help='Unique local work item when sharing a checkout')
    sub = p.add_subparsers(dest='op', required=True)
    start = sub.add_parser('begin')
    start.add_argument('goal')
    start.add_argument('accept')
    for flag in ['visible', 'substantial', 'independent']:
        start.add_argument('--'+flag, action='store_true')
    check = sub.add_parser('check')
    check.add_argument('--fresh', action='store_true')
    check.add_argument('--label', default='focused')
    check.add_argument('argv', nargs=argparse.REMAINDER)
    cap = sub.add_parser('capture')
    cap.add_argument('files', nargs='+')
    for op in ['inspect', 'challenge', 'regression', 'park']:
        sub.add_parser(op).add_argument('evidence')
    review = sub.add_parser('review')
    review.add_argument('tree')
    review.add_argument('reviewer_run')
    review.add_argument('verdict', choices=['pass', 'changes'])
    review.add_argument('evidence')
    accept = sub.add_parser('receive')
    accept.add_argument('packet', type=Path)
    for op in ['status', 'finish', 'brief', 'handoff', 'fingerprint', 'gate']:
        sub.add_parser(op)
    return p


def main(a):
    root = Path(os.fsdecode(git('rev-parse', '--show-toplevel')).rstrip('\n')).resolve()
    original = Path.cwd()
    os.chdir(root)
    if a.op == 'fingerprint':
        print(snapshot()[1])
        return 0
    state = Path.home()/'.local/state/jahrix-stack'/digest(os.fsencode(root))
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(state/'runs.db')
    if os.name == 'posix':
        (state/'runs.db').chmod(0o600)
    db.execute('CREATE TABLE IF NOT EXISTS runs (task TEXT PRIMARY KEY, data TEXT)')
    row = db.execute('SELECT data FROM runs WHERE task=?', (a.task,)).fetchone()
    s = json.loads(row[0]) if row else None
    if a.op == 'gate' and (not s or s.get('finished') or s.get('parked') or s.get('wakes',0) >= 3):
        return 0
    head, tree, paths = snapshot()
    if a.op == 'receive':
        packet = json.loads((original/a.packet).read_text())
        require(isinstance(packet, dict) and packet.get('version') == 1 and head
                and packet.get('head') == head and packet.get('tree') == tree,
                'Handoff mismatch. Check the branch and transferred edits before continuing.')
        # No commands, approvals, directions or passing evidence are imported.
        require(not s or s.get('finished'), 'Do not overwrite another active outcome.')
        require(all(isinstance(packet.get(k), str) and packet[k].strip() for k in ('goal','accept')),
                'Invalid outcome')
        print(json.dumps(dict(goal=packet['goal'], accept=packet['accept'], reverify=True)))
        return 0
    if a.op == 'begin':
        require(a.goal.strip() and a.accept.strip(), 'Provide a sanitized goal and observable acceptance.')
        if s and not s.get('finished'):
            require((s['goal'], s['accept'], s['independent']) == (a.goal, a.accept, a.independent),
                    'An unfinished task exists. Read status or use a separate --task key.')
        else:
            if s:
                db.execute('CREATE TABLE IF NOT EXISTS archive (id TEXT PRIMARY KEY, data TEXT)')
                db.execute('INSERT OR IGNORE INTO archive VALUES (?,?)', (s['id'], row[0]))
            s = dict(id=uuid.uuid4().hex, goal=a.goal, accept=a.accept, independent=a.independent,
                     visible=a.visible, substantial=a.substantial, checks={}, failures={}, started=time.time())
        s['visible'] |= a.visible
        s['substantial'] |= a.substantial
    require(s, 'No checkpoint for this task in this checkout.')
    plan = route(s['goal'], paths)
    plan['visible'] |= s['visible']
    if s['substantial'] or s['independent']:
        plan['depth'] = 'substantial'
    if plan['depth'] == 'substantial' and 'challenge' not in plan['steps']:
        plan['steps'][:0] = ['trace boundaries and alternatives', 'challenge']
    if plan['visible'] and 'quality-loop' not in plan['steps']:
        plan['steps'].insert(-1,'quality-loop')
    s['route'] = plan
    s['visible'] = plan['visible']
    s['substantial'] = plan['depth'] == 'substantial'
    if a.op in ('status', 'handoff', 'brief'):
        if a.op == 'brief':
            print(json.dumps(dict(goal=s['goal'], accept=s['accept'], head=head, tree=tree,
                                  instruction='Read only. Reproduce independently. Give exact failing input, location, expected and actual behavior or explicit coverage limits.')))
        elif a.op == 'handoff':
            require(head, 'Handoff requires a shared base commit.')
            print(json.dumps(dict(version=1, goal=s['goal'], accept=s['accept'], head=head, tree=tree,
                                  dirty=bool(paths), next=pending(s,tree) or ['reverify'], reverify=True)))
        else:
            print(json.dumps(dict(s, current=tree, pending=pending(s, tree)), indent=2))
        return 0
    require(not s.get('finished'), 'Task already closed. Begin a new outcome.')
    result = 0
    if a.op == 'check':
        argv = a.argv[1:] if a.argv[:1] == ['--'] else a.argv
        require(argv, 'Supply a targeted command after --')
        require(re.fullmatch(r'[a-zA-Z0-9_./-]{1,80}',a.label), 'Use a brief, stable, non-secret check label.')
        key = digest(json.dumps([str(original), argv]).encode())
        previous = s['checks'].get(a.label, {})
        if previous.get('key') != key and db.execute("SELECT 1 FROM sqlite_master WHERE name='lessons'").fetchone():
            last = db.execute("SELECT evidence FROM lessons WHERE label=?", (a.label,)).fetchone()
            if last:
                print('Previous regression for this label (evidence only): '+json.dumps(last[0])[:280],file=sys.stderr)
        if not a.fresh and not s.get('parked') and previous.get('tree') == tree and previous.get('key') == key and previous.get('exit') == 0:
            print(json.dumps(dict(cached=True, pending=pending(s,tree))))
            return 0
        s.pop('pass', None)
        s['checks'][a.label] = dict(key=key, tree=tree, exit=None)
        s.pop('parked', None)
        # Invalidate the old proof before a slow command, even if this process dies.
        row = save(db, a.task, row, s)
        t = time.monotonic()
        proc = subprocess.run(argv, cwd=original)
        elapsed = round(time.monotonic()-t, 3)
        _, after, _ = snapshot()
        result = proc.returncode or int(after != tree)
        s['checks'][a.label] = dict(key=key, tree=tree, exit=result, seconds=elapsed)
        if result:
            s.pop('regression', None)
            s.pop('challenge', None)
            s.pop('review', None)
            signature = digest(a.label.encode())
            hits = s['failures'].get(signature, 0) + 1
            s['failures'][signature] = hits
            print('Tree changed during verification.' if after != tree else 'Check failed.', file=sys.stderr)
            if hits >= 2:
                print('Repeated failure. Reduce to a regression test and change the hypothesis.', file=sys.stderr)
        elif all(c['tree'] == tree and c['exit'] == 0 for c in s['checks'].values()):
            s['pass'] = tree
        if s.get('pass') == tree and 'capture' in pending(s,tree):
            candidates = [Path(f) for f in paths if Path(f).suffix.lower() in ('.html','.htm')
                          and Path(f).is_file() and not Path(f).is_symlink()]
            if len(candidates) == 1 and not s.get('external_renderer'):
                a.op, a.files = 'capture', [str(candidates[0].resolve())]
    if a.op == 'capture':
        s['visible'] = plan['visible'] = True
        s.pop('inspection', None)
        s.pop('capture', None)
        row = save(db, a.task, row, s)
        files = [(original/f).resolve(strict=True) for f in a.files]
        s['external_renderer'] = not (len(files) == 1 and files[0].suffix.lower() in ('.html', '.htm'))
        if not s['external_renderer']:
            require(files[0].is_relative_to(root), 'Use a project-local static fixture.')
            output = state/s['id']/tree
            output.mkdir(mode=0o700, parents=True, exist_ok=True)
            run = subprocess.run(['node', str(HERE/'capture.cjs'), str(files[0]), str(output)],timeout=75)
            files = [output/'mobile.png', output/'desktop.png']
            result = run.returncode
        if not result:
            for f in files:
                with f.open('rb') as img:
                    prefix = img.read(24)
                    require(prefix.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR') and
                            all(int.from_bytes(prefix[i:i+4],'big') for i in (16,20)), 'Expected actual PNG screenshots.')
            require(snapshot()[1] == tree, 'Output changed the source tree. Capture outside the checkout.')
            s.update(capture=tree, images={str(f):file_hash(f) for f in files})
            print(*files, sep='\n')
    elif a.op == 'inspect':
        require('capture' not in pending(s, tree) and s.get('capture') == tree, 'Capture the current tree first.')
        require(a.evidence.strip(), 'Describe actual visual observations.')
        s['inspection'] = a.evidence
    elif a.op == 'regression':
        require(s.get('pass') == tree and a.evidence.strip(), 'Run the passing checks and identify the durable correction.')
        db.execute('CREATE TABLE IF NOT EXISTS lessons (label TEXT PRIMARY KEY, evidence TEXT)')
        for label in s['checks']:
            if s['failures'].get(digest(label.encode()),0) >= 2:
                db.execute('INSERT OR REPLACE INTO lessons VALUES (?,?)',(label,a.evidence))
        s.update(regression=tree, correction=a.evidence)
    elif a.op == 'challenge':
        require(a.evidence.strip(), 'Name the counterexample and observed result.')
        s.update(challenge=tree, counterexample=a.evidence)
    elif a.op == 'review':
        require(a.tree == tree and a.reviewer_run.strip() and a.reviewer_run.strip() not in (a.task,s['id']) and a.evidence.strip(),
                'Need current tree, distinct review run reference and evidence.')
        if a.verdict=='pass':
            require(s.get('rejected') != tree, 'Resolve the rejected candidate before recording a pass.')
        else:
            s['rejected'] = tree
        s.update(review=tree if a.verdict=='pass' else None, reviewer=a.reviewer_run, finding=a.evidence)
        s['independent'] = True
    elif a.op == 'park':
        require(a.evidence.strip(), 'Name the specific blocker and safe next step.')
        s['parked'] = a.evidence
    elif a.op == 'finish':
        require(not pending(s, tree), 'Outstanding: '+', '.join(pending(s, tree)))
        s['finished'] = tree
        s['completed'] = time.time()
    elif a.op == 'gate':
        needs = pending(s, tree)
        if not needs:
            return 0
        event = digest(json.dumps([tree, needs, {k:v['exit'] for k,v in s['checks'].items()}], sort_keys=True).encode())
        if event == s.get('last_event'):
            return 0
        s.update(last_event=event, wakes=s.get('wakes',0)+1)
        message = dict(decision='block',reason='Unverified outcome. Continue: '+', '.join(needs)+'. Park a concrete blocker before stopping.')
    if a.op not in ('park','gate'):
        s.pop('parked', None)
    save(db, a.task, row, s)
    if a.op == 'gate':
        print(json.dumps(message))
    else:
        print(json.dumps(dict(route=plan, pending=pending(s,tree), tree=tree, id=s['id'])))
    return result


def save(db, task, row, s):
    data = json.dumps(s)
    with db:
        if row:
            changed = db.execute('UPDATE runs SET data=? WHERE task=? AND data=?', (data,task,row[0]))
            require(changed.rowcount, 'Concurrent update. Re-read status.')
        else:
            db.execute('INSERT INTO runs VALUES (?,?)', (task,data))
    return (data,)


if __name__ == '__main__':
    try:
        sys.exit(main(parser().parse_args()))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as e:
        sys.exit(str(e))

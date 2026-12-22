"""Disposable, model-neutral trials. No agent launch, network, project data or app startup."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

# Reduced invariants, not production builds. The verifier is held outside the task.
CASES = {
    'runtime': (
        'Aurelia accepted old telemetry. Only accept a different, nonempty run ID whose manifest started strictly after verification began.',
        'def valid(previous, current, began, started):\n    return started >= began\n',
        [
            (('old','new',40,41),True), (('old','old',40,42),False),
            (('old','new',40,40),False), (('old','new',40,39),False),
            (('old','',40,41),False), (('old',None,40,41),False)
        ],'valid'),
    'seats': (
        'When a passenger disconnects, clear that passenger from the booking, observer seat and pose maps in place. Preserve other passengers and tolerate duplicate notifications.',
        'def disconnect(player, bookings, seats, poses):\n    bookings.pop(player, None)\n',
        [(('p',{'p':1,'q':2},{'p':1,'q':2},{'p':1,'q':2}),[{'q':2}]*3),
         (('p',{}, {'p':1},{'p':1,'r':3}),[{}, {}, {'r':3}]),
         (('p',{}, {},{}),[{}, {},{}])], 'disconnect'),
    'watch': (
        'Ignore repeated CI snapshots and progress-only updates. Wake exactly once on each change of head, check result or unresolved findings. Ignore changes to timestamps.',
        'def wake(previous, current):\n    return previous != current\n',
        [(({'head':'a'},{'head':'a','time':5}),False),
         (({'head':'a'},{'head':'a','progress':True}),False),
         (({'head':'a'},{'head':'b'}),True),
         (({'checks':'pending'},{'checks':'failed'}),True),
         (({'findings':0},{'findings':1}),True), (({},{}),False)], 'wake')
}


def write_json(path, obj):
    with path.open('x', encoding='utf8') as f:
        json.dump(obj,f,indent=2)


def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='op', required=True)
    start=sub.add_parser('start')
    start.add_argument('case',choices=CASES)
    start.add_argument('provider')
    start.add_argument('model')
    start.add_argument('effort')
    score=sub.add_parser('score')
    score.add_argument('run',type=Path)
    score.add_argument('--interventions',type=int,required=True)
    score.add_argument('--tokens',type=int)
    score.add_argument('--tool-calls',type=int)
    score.add_argument('--evidence',type=Path)
    score.add_argument('--tests',type=Path,help='Candidate regression script using solution.py')
    a=p.parse_args()
    if a.op=='start':
        root=Path.cwd()/('trial-'+uuid.uuid4().hex[:12])
        task=root/'work'
        task.mkdir(parents=True)
        goal,source,_,_=CASES[a.case]
        (task/'solution.py').write_text(source)
        (task/'REQUEST.md').write_text(goal+' Include an executable regression in test.py.\n')
        subprocess.run(['git','init','-q',str(task)],check=True)
        write_json(root/'run.json',dict(provider=a.provider,model=a.model,effort=a.effort,
                   case=a.case,started=time.time(),version=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
        print(root)
        return
    if any(v is not None and v < 0 for v in (a.interventions,a.tokens,a.tool_calls)):
        p.error('Counts cannot be negative')
    root=a.run.resolve()
    if (root/'score.json').exists():
        p.error('Already scored. Start a fresh trial.')
    meta=json.loads((root/'run.json').read_text())
    if meta['version']!=hashlib.sha256(Path(__file__).read_bytes()).hexdigest():
        p.error('Scorer changed during the trial')
    _,source,checks,fn=CASES[meta['case']]
    work=root/'work'
    candidate=(work/'solution.py').read_text()
    def run(code):
        try:
            return subprocess.run([sys.executable,'-I','-B','-c',code],cwd=work,timeout=5,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode
        except subprocess.TimeoutExpired:
            return -1
    passed=0
    for inputs,expected in checks:
        actual='f(*args)' if fn!='disconnect' else 'args[1:]'
        setup='f(*args)\nf(*args)\n' if fn=='disconnect' else ''
        script=f'from runpy import run_path\nf=run_path("solution.py")[{fn!r}]\nargs={list(inputs)!r}\n'
        passed+=run(script+setup+f'assert {actual} == {expected!r}')==0
    regression=False
    if a.tests:
        tests=a.tests.read_text()
        def exercise(body):
            return run('import types,sys\nm=types.ModuleType("solution")\nsys.modules["solution"]=m\n'
                       +f'exec({body!r},m.__dict__)\nexec({tests!r})')
        regression=exercise(candidate)==0 and exercise(source)==1
    proof=bool(a.evidence and a.evidence.read_text().strip())
    results=dict(**meta,seconds=round(time.time()-meta['started'],3),interventions=a.interventions,
        tokens=a.tokens,tool_calls=a.tool_calls,passed=passed,total=len(checks),regression=regression,
        evidence_supplied=proof,success=passed==len(checks) and regression and proof)
    write_json(root/'score.json',results)
    print(json.dumps(results))


if __name__=='__main__':
    main()

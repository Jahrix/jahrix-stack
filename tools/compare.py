"""Compare like-for-like local trial results. No provider calls or implied permission."""
import argparse
import collections
import json
import statistics
from pathlib import Path


def compare(paths):
    groups=collections.defaultdict(list)
    seen=set()
    for f in paths:
        if f.resolve() in seen:
            continue
        seen.add(f.resolve())
        r=json.loads(f.read_text())
        key=tuple(r[k] for k in ('version','case','provider','model','effort'))
        groups[key].append(r)
    for (version,case,provider,model,effort),rows in sorted(groups.items()):
        def median(key):
            values=[r[key] for r in rows]
            return statistics.median(values) if None not in values else None
        yield dict(version=version[:12],case=case,provider=provider,model=model,effort=effort,
                   trials=len(rows),successes=sum(r['success'] for r in rows),
                   correct=sum(r['passed']==r['total'] for r in rows),
                   regressions=sum(r['regression'] for r in rows),
                   interventions=median('interventions'),seconds=median('seconds'),
                   tokens=median('tokens'),tool_calls=median('tool_calls'))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('scores',type=Path,nargs='+')
    for row in compare(p.parse_args().scores):
        print(json.dumps(row))

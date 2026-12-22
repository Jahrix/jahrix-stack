"""Summarize recurring local failure signatures. No transcripts, shell history or model calls."""
import collections
import contextlib
import json
import sqlite3
from pathlib import Path


def recurring(root):
    groups=collections.defaultdict(lambda: [0,0])
    for path in root.glob('*/runs.db'):
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:  # Windows keeps open files locked
            for table in ('runs','archive'):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                    for (row,) in db.execute('SELECT data FROM '+table):
                        state=json.loads(row)
                        for key,count in state['failures'].items():
                            counts=groups[(path.parent.name[:10],key[:16])]
                            counts[0]+=count
                            counts[1]+=int(bool(state.get('finished')))
    return [dict(checkout=p,check=k,failures=f,resolved_runs=r)
            for (p,k),(f,r) in groups.items() if f>=2]


if __name__=='__main__':
    print(json.dumps(recurring(Path.home()/'.local/state/jahrix-stack')))

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import runpy
import unittest

BENCH = Path(__file__).resolve().parents[1]/'tools/bench.py'
CORRECTIONS = {
    'runtime': (
        'def valid(previous, current, began, started):\n    return bool(current) and current != previous and started > began\n',
        'from solution import valid\nassert not valid("A","B",1,1)\nassert not valid("A","A",1,3)\n'),
    'seats': (
        'def disconnect(player, bookings, seats, poses):\n    for cache in (bookings,seats,poses):\n        cache.pop(player,None)\n',
        'from solution import disconnect\na={"P":1,"Q":2}\ndisconnect("P",{},{},a)\nassert a=={"Q":2}\n'),
    'watch': (
        'def wake(previous,current):\n    return any(previous.get(k)!=current.get(k) for k in ("head","checks","findings"))\n',
        'from solution import wake\nassert not wake({"head":"a"},{"head":"a","time":3})\n')
}


class Bench(unittest.TestCase):
    def test_trials(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case,(fix,regression) in CORRECTIONS.items():
                for corrected in (False,True):
                    start=[sys.executable,str(BENCH),'start',case,'fixture','reference','none']
                    trial=Path(subprocess.check_output(start,cwd=tmp,text=True).strip())
                    test=trial/'work/test.py'
                    test.write_text(regression)
                    red=subprocess.run([sys.executable,str(test)],capture_output=True)
                    self.assertIn(b'AssertionError',red.stderr)
                    if corrected:
                        (trial/'work/solution.py').write_text(fix)
                    proof=trial/'evidence'
                    proof.write_bytes(red.stderr)
                    score=[sys.executable,str(BENCH),'score',str(trial),'--interventions','0',
                           '--tests',str(test),'--evidence',str(proof)]
                    result=json.loads(subprocess.check_output(score,text=True))
                    self.assertEqual(result['success'],corrected)
                    self.assertEqual(result['regression'],corrected)
                    self.assertEqual(result['passed']==result['total'],corrected)
                    self.assertIsNone(result['tokens'])
                    self.assertGreater(result['seconds'],0)
                    self.assertNotEqual(subprocess.run(score,capture_output=True).returncode,0)
            compare=runpy.run_path(str(BENCH.with_name('compare.py')))['compare']
            pairs=list(compare(Path(tmp).glob('trial-*/score.json')))
            self.assertEqual(len(pairs),3)
            for row in pairs:
                self.assertEqual((row['successes'],row['correct'],row['trials']),(1,1,2))

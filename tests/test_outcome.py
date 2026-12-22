import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT/'skills/intent-first/scripts'
PROGRAM = SCRIPTS/'outcome.py'
route = runpy.run_path(str(PROGRAM))['route']
pr = runpy.run_path(str(ROOT/'skills/babysit-pr/scripts/pr-wait'))


class Outcome(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.repo = self.home/'repo'
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        self.git('init','-q')
        self.task = 'active'
        self.file = self.repo/'feature.txt'
        self.file.write_text('ready')
        self.proof = ('check','--',sys.executable,'-c','assert open("feature.txt").read()=="ready"')

    def test_hook_routes_only_the_new_message_after_a_handoff(self):
        history = 'Context handoff (full_thread_summary):\nfix the broken mobile layout and migrate auth.\n\nUser message:\n'
        def fire(prompt):
            return subprocess.run([sys.executable, '-I', str(SCRIPTS/'hook.py')], env=self.env, text=True,
                capture_output=True, check=True, input=json.dumps(dict(
                    hook_event_name='UserPromptSubmit', session_id='s', cwd=str(self.repo), prompt=prompt))).stdout
        self.assertEqual(fire(history+'what changed?'), '')
        self.assertEqual(fire(history+'Continue where you left off.'), '')
        self.assertIn('intent-first', fire(history+'Fix the clipped mobile departures page'))
        self.assertIn('intent-first', fire('Fix the login crash.\nUser message:\nis shown twice'))

    def test_hook_stays_silent_for_questions_and_notices(self):
        def fire(prompt):
            return subprocess.run([sys.executable, '-I', str(SCRIPTS/'hook.py')], env=self.env, text=True,
                capture_output=True, check=True, input=json.dumps(dict(
                    hook_event_name='UserPromptSubmit', session_id='s', cwd=str(self.repo), prompt=prompt))).stdout
        quiet = ['Did you fix the bug?', 'Does the build fail on CI?', 'Is the auth change still broken?',
                 'Should we refactor the server?', 'Which change broke auth?', 'Can you explain how to add a button?',
                 'tell me why the build fails', 'where do we add the session token?', "what's broken",
                 "Don't edit anything. Would we need to change the auth?",
                 'investigate why login fails, read only',
                 'Please do not change anything; check whether the server migration is broken',
                 '<task-notification>the auth fix failed</task-notification>']
        work = ['Can you fix the broken login page?', 'Why does login crash? Fix the auth bug.',
                'The mobile page is still clipped.', 'please refactor the server auth']
        self.assertEqual([p for p in quiet if fire(p)], [])
        self.assertEqual([p for p in work if not fire(p)], [])

    def git(self,*args):
        return subprocess.check_output(['git',*args],cwd=self.repo,env=self.env)

    def call(self,*args,code=0):
        r = subprocess.run([sys.executable,'-I',str(PROGRAM),'--task',self.task,*args],
                           cwd=self.repo, capture_output=True,text=True,env=self.env)
        self.assertEqual(r.returncode, code, (args, r.stdout, r.stderr))
        return r.stdout if code==0 else r.stderr

    def begin(self,*flags):
        return json.loads(self.call('begin','Fix the counter','ready',*flags))

    def status(self):
        return json.loads(self.call('status'))

    def test_route(self):
        self.assertEqual(route('Correct a typo')['steps'],['focused proof'])
        self.assertTrue(route('replace behavior',['src/AuthToken.ts'])['sensitive'])
        self.assertTrue(route('change',['app/Checkout.tsx'])['visible'])
        self.assertTrue(route('This still fails')['reproduce'])
        self.assertEqual(route('Refactor the engine')['depth'],'substantial')
        self.assertTrue(route('update dependencies',['package.json'])['sensitive'])

    def test_untracked_cache_recovery(self):
        self.begin()
        self.call(*self.proof)
        self.assertTrue(json.loads(self.call(*self.proof))['cached'])
        self.file.write_text('wrong')
        self.assertIn('check',self.call('finish',code=1))
        self.call(*self.proof,code=1)
        self.assertIn('Repeated failure',self.call(*self.proof,code=1))
        self.file.write_text('ready')
        self.call(*self.proof)
        self.assertIn('regression',self.call('finish',code=1))
        self.call('regression','fixture: change feature.txt bytes under the same name')
        self.call('finish')
        self.assertEqual(self.status()['pending'],[])
        lessons=runpy.run_path(str(SCRIPTS/'lessons.py'))['recurring']
        self.assertEqual(lessons(self.home/'.local/state/jahrix-stack')[0]['failures'],2)
        self.begin()
        self.assertNotIn('regression',self.status()['pending'])
        self.assertEqual(lessons(self.home/'.local/state/jahrix-stack')[0]['resolved_runs'],1)
        run=subprocess.run([sys.executable,'-I',str(PROGRAM),*self.proof],cwd=self.repo,env=self.env,capture_output=True)
        self.assertIn(b'change feature.txt bytes',run.stderr)

    def test_all_labels_and_during_check(self):
        self.begin()
        self.call(*self.proof)
        self.call('check','--label','negative','--',sys.executable,'-c','exit(1)',code=1)
        self.call('finish',code=1)
        self.call('check','--label','negative','--',sys.executable,'-c','assert 1')
        self.assertFalse(self.status()['pending'])
        self.call('check','--',sys.executable,'-c','open("feature.txt","w").write("changed")',code=1)
        self.call('finish',code=1)

    def test_index_only_and_deleted(self):
        self.git('add','feature.txt')
        first=self.call('fingerprint')
        self.file.write_text('wrong')
        self.git('add','feature.txt')
        self.file.write_text('ready')
        self.assertNotEqual(first,self.call('fingerprint'))
        self.file.unlink()
        self.assertNotEqual(first,self.call('fingerprint'))

    def test_review(self):
        info = self.begin('--independent')
        self.call(*self.proof)
        self.call('challenge','empty input tested')
        brief=json.loads(self.call('brief'))
        self.assertNotIn('counterexample',brief)
        self.assertNotIn('checks',brief)
        self.call('review',brief['tree'],info['id'],'pass','my own verdict',code=1)
        self.call('review',brief['tree'],'fixture-run','changes','empty input invalid')
        self.call('finish',code=1)
        self.call('review',brief['tree'],'another','pass','ignored finding',code=1)
        (self.repo/'other').write_text('fix')
        self.call('review',brief['tree'],'fixture-run','pass','stale',code=1)
        self.call(*self.proof)
        self.call('challenge','new edge case')
        self.call('review',self.status()['current'],'second-fixture','pass','empty input covered')
        self.call('finish')

    def test_handoff(self):
        # Use the actual source commit in a disposable copy. No synthetic commits.
        base = self.home/'clone'
        self.git('clone','-q','--no-hardlinks',str(ROOT),str(base))
        self.repo=base
        self.begin()
        packet=self.home/'packet.json'
        self.call('park','awaiting device')
        self.assertEqual(self.call('gate'),'')
        packet.write_text(self.call('handoff'))
        self.assertNotIn(str(self.home),packet.read_text())
        self.assertNotIn('reviewer',packet.read_text())
        self.task='destination'
        self.assertTrue(json.loads(self.call('receive',str(packet)))['reverify'])
        (base/'new.txt').write_text('different')
        self.call('receive',str(packet),code=1)
        self.assertIn('check', self.begin()['pending'])

    def test_hook(self):
        sid='disposable'
        self.task=hashlib.sha256(sid.encode()).hexdigest()[:24]
        def fire(kind='Stop',**fields):
            event=dict(hook_event_name=kind,cwd=str(self.repo),session_id=sid)
            r=subprocess.run([sys.executable,'-I',str(SCRIPTS/'hook.py')],input=json.dumps(dict(event,**fields)),
                             text=True,capture_output=True,env=self.env,cwd=self.repo,check=True)
            return r.stdout
        self.assertEqual(fire(),'')
        self.assertEqual(fire('UserPromptSubmit',prompt='Change a typo'),'')
        self.assertIn(self.task,fire('UserPromptSubmit',prompt='Fix the auth dialog'))
        self.begin()
        self.assertEqual(fire(agent_id='child'),'')
        self.assertEqual(fire(stop_hook_active=True),'')
        self.assertEqual(json.loads(fire())['decision'],'block')
        self.assertEqual(fire(),'')
        self.call(*self.proof)
        self.assertEqual(fire(),'')
        self.file.write_text('wrong')
        self.assertEqual(json.loads(fire())['decision'],'block')
        self.call('park','No renderer')
        self.assertEqual(fire(),'')

    def test_interruption(self):
        self.begin()
        self.call(*self.proof)
        self.call('check','--fresh','--','missing-executable-fixture',code=1)
        self.assertIsNone(self.status()['checks']['focused']['exit'])
        self.call('finish',code=1)
        self.call('begin','unrelated','overwrite',code=1)
        self.call(*self.proof)
        self.call('finish')

    def test_visual_requirement(self):
        self.begin('--visible')
        self.call(*self.proof)
        self.call('inspect','not captured',code=1)
        self.call('capture','feature.txt',code=1)
        self.call('finish',code=1)
        self.assertIn('capture', self.status()['pending'])

    @unittest.skipUnless(os.environ.get('JAH_VISUAL_TEST'), 'requires local Playwright')
    def test_visual(self):
        path=self.repo/'board.html'
        path.write_text('<main style="width:780px"><button>Next departure</button></main>')
        self.begin()
        self.call(*self.proof,code=1)
        self.assertIn('capture',self.status()['pending'])
        path.write_text(path.read_text().replace('780px','min(100%,780px)'))
        self.call(*self.proof)
        self.assertIn('inspect',self.call('finish',code=1))
        self.assertEqual(len(self.status()['images']),2)
        self.call('inspect','test attestation')
        Path(next(iter(self.status()['images']))).write_bytes(b'invalid')
        self.call('finish',code=1)


class Watch(unittest.TestCase):
    def test_edited_comment(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(pr['Watcher'].__init__.__globals__,STATE_DIR=Path(tmp)):
            w=pr['Watcher']('sample/repo',1,'any-change',10)
            w.baseline=False
            w.required={'ci'}
            w.fetch_checks=lambda:{}
            comment=dict(id='42',url='fixture',author=dict(login='chatgpt-codex-connector',__typename='Bot'))
            w.fetch_pr=lambda:dict(state='OPEN',viewer='me',author={'login':'author'},headRefOid='aaa',
               baseRefName='main',mergeStateStatus='CLEAN',comments=dict(nodes=[comment]),reviews=dict(nodes=[]),
               reviewThreads=dict(nodes=[]))
            def body(finding,heading='🔄 Running'):
                data=dict(code_review=dict(status='running',has_any_findings=finding,has_unresolved_findings=False))
                return ('<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 '+json.dumps(data)+
                        ' -->\n<details>\n<summary><strong>Codex Review Summary</strong>: '+heading+'</summary>')
            comment['body']=body(False)
            w.poll()
            self.assertEqual(w.events,0)
            with contextlib.redirect_stdout(io.StringIO()):
                for update in [body(True),body(False,'Complete')]:
                    comment['body']=update
                    with self.assertRaises(SystemExit):
                        w.poll()
                    self.assertEqual(w.events,1)
                    w.poll()
                    self.assertEqual(w.events,0)
            quiet=pr['connector_progress']
            self.assertFalse(quiet('someone',True,body(False)))
            self.assertFalse(quiet('chatgpt-codex-connector',False,body(False)))
            self.assertFalse(quiet('chatgpt-codex-connector',True,body(False).replace('running','unknown')))

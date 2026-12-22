"""Codex and Claude command hooks. No shell commands from prompts or project files."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from outcome import digest, route


def handle(event):
    kind = event.get('hook_event_name')
    if event.get('agent_id') or not event.get('session_id'):
        return
    key = digest(event['session_id'].encode())[:24]
    script = Path(__file__).with_name('outcome.py')
    if kind == 'UserPromptSubmit':
        prompt = event.get('prompt') or ''
        if prompt.startswith(('Context handoff', 'Provider context handoff')):
            # T3 prepends old turns when a thread changes provider; only the new message is a request.
            prompt = prompt.rsplit('\nUser message:\n', 1)[-1]
        if re.match(r'(?i)^\s*(why|explain|what|how|read[- ]only|plan only|do not edit)\b',prompt):
            return
        if not re.search(r'\b(fix|repair|implement|change|add|build|remove|replace|refactor|create|improve|redesign|migrate|update|make|broken|fails?|crashes?|still|wrong|clipped|disappears?|overflows?|disconnects?|missing)\b', prompt, re.I):
            return
        plan = route(prompt)
        if plan['depth']=='focused' and not plan['visible'] and not plan['reproduce']:
            return
        context = ('For an authorized engineering change use Jahrixstack intent-first. '
                   f'Outcome key --task {key}. Suggested: '+', '.join(plan['steps'])+
                   '. Preserve read-only requests and permissions.')
        print(json.dumps({'hookSpecificOutput': {'hookEventName':kind, 'additionalContext':context}}))
    elif kind == 'Stop' and not event.get('stop_hook_active'):
        cwd = event.get('cwd')
        if not cwd or not Path(cwd).is_dir():
            return
        state = Path.home()/'.local/state/jahrix-stack'
        if not state.is_dir():
            return
        root = subprocess.run(['git','--no-optional-locks','-C',cwd,'rev-parse','--show-toplevel'],
                              capture_output=True, timeout=3)
        if root.returncode:
            return
        db = state/digest(os.fsencode(Path(os.fsdecode(root.stdout).rstrip('\n')).resolve()))/'runs.db'
        if not db.exists():
            return
        result = subprocess.run([sys.executable,'-I',str(script),'--task',key,'gate'],
                                cwd=cwd, capture_output=True, timeout=15)
        if result.returncode:
            print('Jahrixstack could not read verification evidence. Check status.',file=sys.stderr)
        elif result.stdout:
            print(result.stdout.decode().strip())


if __name__=='__main__':
    handle(json.load(sys.stdin))

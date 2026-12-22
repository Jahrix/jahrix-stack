"""Read-only checks for the installed coordination regressions. Prints only file names and checks."""
import json
from pathlib import Path
import re
import sys


def audit(home):
    errors=[]
    for name in ['.agents/RULES.md','.codex/AGENTS.md','.agents/phase-plan-workflow.md',
                 '.agents/skills/auto-loop/SKILL.md']:
        p=home/name
        if not p.exists():
            continue
        text=p.read_text()
        for line in text.splitlines():
            if re.search(r'(?i)(?:many builds|an hour|big jobs?).*(?:get a yes|approv|ask)|wait for my approval|stop after each phase|STOP. Do not start the next phase',line):
                errors.append(name+' routine approval')
        if name in ('.agents/RULES.md','.codex/AGENTS.md'):
            if not all(word in text for word in ('extra costs','destructive','credential','publication','merges','intent-first')):
                errors.append(name+' check authority and outcome routing')
    for name in ['.claude','.claude-b','.claude-a','.codex','.agents','.config/opencode']:
        root=home/name
        if not root.exists():
            continue
        if name!='.codex':
            for skill in ('intent-first','duo-loop'):
                if not (root/'skills'/skill/'SKILL.md').is_file():
                    errors.append(name+' missing '+skill)
        cfg=root/('hooks.json' if name=='.codex' else 'settings.json')
        if (name.startswith('.claude') or name=='.codex') and cfg.is_file():
            hooks=json.loads(cfg.read_text())['hooks']
            for event in ('UserPromptSubmit','Stop'):
                count=sum('intent-first/scripts/hook.py' in h.get('command','') for m in hooks.get(event,[]) for h in m['hooks'])
                if count!=1:
                    errors.append(name+' check '+event+' registration')
    return errors


if __name__=='__main__':
    failures=audit(Path.home())
    print(json.dumps(failures or ['configuration checks passed']))
    sys.exit(bool(failures))

"""Install the skills listed in NEW for Claude and Codex. Copies instead of symlinks, so Windows needs no extra rights.

Re-running is safe. Every file it replaces is copied to the backup folder first. It does not edit
instructions, trust Codex hooks, start anything or touch `~/.config/jahrix-stack/megacook-routes.json`.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import time

REPO = Path(__file__).resolve().parents[1]
MARKER = 'intent-first/scripts/hook.py'
NEW = ('intent-first', 'duo-loop', 'megacook', 'design-principles', 'project-goals')
UPDATED = ('babysit-pr', 'council', 'full-send', 'full-stop')  # replaced only where already installed
SKIP = shutil.ignore_patterns('__pycache__', '*.pyc')


def install(home, python=sys.executable):
    if sys.version_info < (3, 10):
        raise SystemExit('Python 3.10 or newer is required')
    backup = home/'.local/state/jahrix-stack'/('before-windows-' + time.strftime('%Y%m%d-%H%M%S'))

    def keep(path):
        saved = backup/path.relative_to(home)
        if path.exists() and not saved.exists():
            saved.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if path.is_dir() else shutil.copy2)(path, saved)

    hosts = [d for d in ('.agents', '.claude', '.claude-a', '.claude-b', '.codex') if (home/d).is_dir()]
    if not hosts:
        raise SystemExit('No Claude or Codex folder found in ' + str(home))
    # Codex reads skills from .agents.
    roots = [d for d in hosts if d != '.codex']
    if '.codex' in hosts and '.agents' not in roots:
        roots.append('.agents')
    for root in roots:
        for skill in NEW + UPDATED:
            dest = home/root/'skills'/skill
            if skill in UPDATED and not dest.exists():
                continue
            keep(dest)
            shutil.copytree(REPO/'skills'/skill, dest, dirs_exist_ok=True, ignore=SKIP)

    share = home/'.local/share/jahrix-stack/intent-first'
    for item in ('skills', 'tools'):
        shutil.copytree(REPO/item, share/item, dirs_exist_ok=True, ignore=SKIP)

    script = (share/'skills'/MARKER).as_posix()
    command = f'"{Path(python).as_posix()}" -I -X utf8 "{script}"'
    configs = [home/d/'settings.json' for d in hosts if d.startswith('.claude')]
    if '.codex' in hosts:
        configs.append(home/'.codex/hooks.json')
    for config in configs:
        data = json.loads(config.read_text(encoding='utf-8-sig')) if config.exists() else {}
        hooks = data.setdefault('hooks', {})
        changed = False
        for event in ('UserPromptSubmit', 'Stop'):
            groups = hooks.setdefault(event, [])
            if any(MARKER in h.get('command', '') for g in groups for h in g.get('hooks', [])):
                continue
            hook = {'type': 'command', 'command': command, 'timeout': 10}
            if os.name == 'nt' and config.name == 'hooks.json':
                # Codex runs hooks in PowerShell, where a quoted program needs the call operator.
                hook['commandWindows'] = '& ' + command
            groups.append({'hooks': [hook]})
            changed = True
        if changed:
            keep(config)
            temp = config.with_name(config.name + '.jahrix-tmp')
            temp.write_text(json.dumps(data, indent=2), encoding='utf-8')
            temp.replace(config)
    return dict(installed=roots, configs=[str(c) for c in configs], backup=str(backup))


if __name__ == '__main__':
    print(json.dumps(install(Path.home()), indent=2))

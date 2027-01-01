"""Install the skills, guards and tools of this checkout for Claude, Codex and Gemini, and take out what it replaced.

Re-running changes nothing. Whatever it replaces or retires moves to the backup folder it prints. It copies instead of linking, so
Windows needs no extra rights. It starts nothing, and it leaves every setting and hook it does not know alone.
"""
import filecmp
import json
import os
from pathlib import Path
import shutil
import sys
import time

REPO = Path(__file__).resolve().parents[1]
SKIP = shutil.ignore_patterns('__pycache__', '*.pyc')
# What an earlier version put there and nothing uses any more. The reasons are in README.md.
RETIRED = {'skills': ('duo-loop', 'council', 'nine-judge', 'verify-pr', 'babysit-pr', 'file-pr', 'full-send', 'full-stop',
                      'leaving-pr-comments', 'modernize', 'takeover'),
           'hooks': ('test-guard.sh', 'estimate-guard.sh', 'verify-stop.sh', 'slop-guard.sh', 'call-budget.sh', 'usage-handoff.sh',
                     'politics-guard.sh', 'tests')}
DEAD_HOOKS = ('intent-first/scripts/hook.py', 'hooks/verify-stop.sh', 'hooks/estimate-guard.sh')
GATE = 'hooks/bash-gate.sh'
HEADER = '<!-- Copy of ~/.agents/RULES.md -->\n'


def same(a, b):
    if a.is_file() or b.is_file():
        return a.is_file() and b.is_file() and filecmp.cmp(a, b, shallow=False)
    names = {p.name for p in a.iterdir() if p.name != '__pycache__'}
    return b.is_dir() and names == {p.name for p in b.iterdir() if p.name != '__pycache__'} and all(same(a/n, b/n) for n in names)


class Install:
    def __init__(self, home):
        self.home, self.changed, self.saved = home, [], False
        self.backup = home/'.local/state/jahrix-stack'/('before-' + time.strftime('%Y%m%d-%H%M%S') + f'-{os.getpid()}')

    def retire(self, path):
        """Moves it to the backup. A link is only unlinked, because what it points to belongs to somebody else."""
        if path.is_symlink():
            path.unlink()
        elif path.exists():
            saved = self.backup/path.relative_to(self.home)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(path, saved)
            self.saved = True
        else:
            return
        self.changed.append('- ' + path.relative_to(self.home).as_posix())

    def copy(self, source, target):
        if target.exists() and not target.is_symlink() and same(source, target):
            return
        self.retire(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree(source, target, ignore=SKIP) if source.is_dir() else shutil.copy2(source, target))
        self.changed.append('+ ' + target.relative_to(self.home).as_posix())

    def write(self, target, text):
        if target.exists() and target.read_text(encoding='utf-8-sig') == text:
            return
        if target.exists():
            saved = self.backup/target.relative_to(self.home)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
            self.saved = True
        temp = target.with_name(target.name + '.jahrix-tmp')
        temp.write_text(text, encoding='utf-8', newline='\n')
        temp.replace(target)
        self.changed.append('+ ' + target.relative_to(self.home).as_posix())

    def settings(self, path):
        """Takes out the hooks that are gone and points the one command guard at PowerShell too."""
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        before = json.dumps(data)
        for event, groups in list(data.get('hooks', {}).items()):
            for group in list(groups):
                group['hooks'] = [h for h in group.get('hooks', []) if not any(dead in h.get('command', '') for dead in DEAD_HOOKS)]
                gate = [h for h in group['hooks'] if GATE in h.get('command', '')]
                if group.get('matcher') == 'Bash' and gate:
                    # Another command in the same group keeps its own matcher.
                    group['hooks'] = [h for h in group['hooks'] if h not in gate]
                    groups.append({**group, 'matcher': 'Bash|PowerShell', 'hooks': gate})
            data['hooks'][event] = [group for group in groups if group['hooks']]
            if not data['hooks'][event]:
                del data['hooks'][event]
        if json.dumps(data) != before:
            self.write(path, json.dumps(data, indent=2, ensure_ascii=False) + '\n')

    def run(self):
        # One folder for each account, whatever it is called. A name alone is not enough: Claude writes settings.json into a real one.
        claude = sorted(d.name for d in self.home.glob('.claude*') if d.is_dir() and (d.name == '.claude' or (d/'settings.json').is_file()))
        others = [name for name in ('.codex', '.gemini') if (self.home/name).is_dir()]
        if not claude and not others:
            raise SystemExit(f'No Claude, Codex or Gemini folder in {self.home}')
        for root in ['.agents', *claude]:  # Codex and Gemini read .agents
            for skill in sorted((REPO/'skills').iterdir()):
                self.copy(skill, self.home/root/'skills'/skill.name)
            for name in RETIRED['skills']:
                self.retire(self.home/root/'skills'/name)
        for folder, target in (('shell', 'hooks'), ('git', 'git-hooks')):
            for file in sorted((REPO/'guards'/folder).iterdir()):
                if file.is_file():
                    self.copy(file, self.home/'.agents'/target/file.name)
        share = self.home/'.local/share/jahrix-stack/intent-first'
        for file in sorted((REPO/'tools').glob('*.py')):
            self.copy(file, share/'tools'/file.name)
        for path in [*(self.home/d/'settings.json' for d in claude), self.home/'.codex/hooks.json']:
            if path.is_file():
                self.settings(path)
        # Sessions that were already open still call this. A missing file would read as "blocked" to them.
        old = share/'skills'/DEAD_HOOKS[0]
        if old.exists():
            self.write(old, '"""Retired. Stays until no session from before 2026-12-31 is left."""\n')
        for name in RETIRED['hooks']:
            path = self.home/'.agents/hooks'/name
            if path.is_file() and name in ('test-guard.sh', 'estimate-guard.sh', 'verify-stop.sh'):
                self.write(path, '#!/bin/sh\n# Retired. Stays until no session from before 2026-12-31 is left.\nexit 0\n')
            else:
                self.retire(path)
        rules = self.home/'.agents/RULES.md'
        for name in others if rules.is_file() else []:
            self.write(self.home/name/'AGENTS.md', HEADER + rules.read_text(encoding='utf-8-sig'))
        return {'changed': self.changed, 'backup': str(self.backup) if self.saved else None}


if __name__ == '__main__':
    if sys.version_info < (3, 10):
        raise SystemExit('Python 3.10 or newer is required')
    os.umask(0o022)
    print(json.dumps(Install(Path(sys.argv[1]) if sys.argv[1:] else Path.home()).run(), indent=1))

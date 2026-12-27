"""Time one check and append the result to a local JSON Lines file. The check's output is never stored."""
import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import time


def measure(command, repeat):
    """Stop at the first failure, so a broken check is never averaged into a timing."""
    resolved = shutil.which(command[0]) or command[0]
    argv = [resolved, *command[1:]]
    # Windows runs batch files through cmd.exe, which parses the arguments again: x&ver would start ver.
    if os.name == 'nt' and resolved.rstrip(' .').lower().endswith(('.cmd', '.bat')) and any(c in a for a in argv for c in '&|<>^%!"\r\n'):
        raise ValueError('cmd.exe would reinterpret an argument of this batch file. Call the program behind it directly')
    seconds = []
    for _ in range(repeat):
        start = time.perf_counter()
        code = subprocess.run(argv).returncode
        seconds.append(round(time.perf_counter() - start, 4))
        if code:
            return seconds, code
    return seconds, 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', required=True, help='same label before and after a change')
    parser.add_argument('--mode', required=True, choices=('synthetic', 'runtime'))
    parser.add_argument('--log', required=True, type=Path)
    parser.add_argument('--repeat', type=int, choices=range(1, 21), default=1, metavar='1..20')
    parser.add_argument('--candidate', help='commit or artifact hash under test')
    parser.add_argument('--state', choices=('cold', 'warm'), help='cold or warm run state')
    parser.add_argument('command', nargs=argparse.REMAINDER, help='-- executable arg ...')
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('supply a command after --')
    try:
        seconds, code = measure(command, args.repeat)
    except OSError as e:
        parser.error('cannot start the check: ' + type(e).__name__)
    except ValueError as e:
        parser.error(str(e))
    passing = seconds[:-1] if code else seconds
    median = round(statistics.median(passing), 4) if passing else None
    # Arguments can hold paths or tokens, so only the program name is kept.
    row = dict(at=int(time.time()), label=args.label, mode=args.mode, state=args.state,
               candidate=args.candidate, program=Path(command[0]).name,
               status='failed' if code else 'passed', exit=code,
               seconds=seconds, median=median)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open('a', encoding='utf-8') as f:
        f.write(json.dumps(row) + '\n')
    raise SystemExit(code)

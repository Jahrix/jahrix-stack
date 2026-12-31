"""The whole suite, one process for each test, four at a time. Same tests as `python -m unittest discover -s tests`, in less than half the time."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def one(name):
    done = subprocess.run([sys.executable, '-m', 'unittest', name], cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    # A test that did not run is not a test that passed.
    return name, done.returncode == 0 and 'Ran 1 test in' in done.stderr, 'skipped=1' in done.stderr, done.stdout + done.stderr


def main():
    found = sorted(names(unittest.defaultTestLoader.discover(str(HERE))))
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        results = list(pool.map(one, found))
    failed = [result for result in results if not result[1]]
    for name, _, _, output in failed:
        print(f'FAILED {name}\n{output}')
    print(f'Ran {sum(ok and not skipped for _, ok, skipped, _ in results)} tests, {len(failed)} failed, {sum(skipped for _, _, skipped, _ in results)} skipped')
    return bool(failed) or not found


if __name__ == '__main__':
    sys.exit(main())

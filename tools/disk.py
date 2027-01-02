"""Find and remove rebuildable agent build output. Dry run by default; pass --apply to delete.

Only what can't be anything else: a Cargo target with its tag, a Gradle "build" beside its build file, a .NET "obj" with its assets file.
Git has to ignore it. bin, artifacts and node_modules stay: people keep databases, downloads and running servers in them.

  disk.py [ROOT ...] [--temp DIR] [--age-hours 48] [--max-gb 40]
          [--exclude PATH ...] [--archive DIR ...] [--apply] [--auto]

An installer keeps its build output, unless the same bytes lie in an archive folder. Name those with --archive, or one a line in
~/.config/jahrix-stack/installer-archives.txt.
"""
import argparse
import ctypes
from ctypes import wintypes
import fnmatch
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

REPARSE_POINT = 0x400
SPARSE_FILE = 0x200
SKIP_WALK = {'.git', '.hg', '.svn', '__pycache__'}
GRADLE_MARKERS = ('build.gradle', 'build.gradle.kts')
ASIDE = '.jahrix-pruning'
INSTALLER_PATTERNS = ('*setup*.exe', '*.msi')
RELEASE_JAR_DIRS = {'libs', 'release', 'dist'}
# Agents and people put these in build output too, and no build makes them again.
KEPT_DIRS = {'evidence', 'screenshots', 'recordings', 'captures', 'saves', 'backup', 'backups'}
KEPT_FILES = ('*.db', '*.sqlite', '*.sqlite3', '*.patch', '*.diff', '*.bundle')
ARCHIVES_FILE = Path.home() / '.config/jahrix-stack/installer-archives.txt'
STATE_DIR = Path.home() / '.local/state/jahrix-stack'
AUTO_INTERVAL_SECONDS = 12 * 3600


def norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def under(path, prefix):
    p, pre = norm(path), norm(prefix).rstrip('\\/')
    return p == pre or p.startswith(pre + os.sep)


def is_link(path):
    """True for symlinks, NTFS junctions, and any unreadable entry."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & REPARSE_POINT)


def _k32():
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.GetCompressedFileSizeW.restype = wintypes.DWORD
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


K32 = _k32() if os.name == 'nt' else None
INVALID_HANDLE = ctypes.c_void_p(-1).value


def _win_disk_size(path):
    hi = wintypes.DWORD(0)
    lo = K32.GetCompressedFileSizeW(str(path), ctypes.byref(hi))
    if lo == 0xFFFFFFFF and ctypes.get_last_error() != 0:
        return None
    return (hi.value << 32) | lo


def running_exes():
    """Executable paths of running processes on Windows, without touching any process."""
    if os.name != 'nt':
        return []

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)), ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260),
        ]

    snap = K32.CreateToolhelp32Snapshot(0x2, 0)
    if snap == INVALID_HANDLE:
        return []
    exes = []
    try:
        entry = PROCESSENTRY32W(dwSize=ctypes.sizeof(PROCESSENTRY32W))
        buf = ctypes.create_unicode_buffer(1024)
        ok = K32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            h = K32.OpenProcess(0x1000, False, entry.th32ProcessID)
            if h:
                try:
                    size = wintypes.DWORD(len(buf))
                    if K32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                        exes.append(norm(buf.value))
                finally:
                    K32.CloseHandle(h)
            ok = K32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        K32.CloseHandle(snap)
    return exes


def is_locked_handle(path, is_dir=False):
    """Non-mutating check on Windows: True if another process holds a handle or CWD on path."""
    if os.name != 'nt':
        return False
    flags = 0x02000000 if is_dir else 0x80  # FILE_FLAG_BACKUP_SEMANTICS vs FILE_ATTRIBUTE_NORMAL
    h = K32.CreateFileW(str(path), 0x00010000, 0, None, 3, flags, None)  # DELETE, FILE_SHARE_NONE, OPEN_EXISTING
    if h == INVALID_HANDLE:
        return True
    K32.CloseHandle(h)
    return False


def folder_in_use(path, checkout, exes):
    """True if any process runs from checkout/path, or holds a handle on path or its top-level files."""
    roots = [checkout, path] if checkout else [path]
    for exe in exes:
        if any(under(exe, r) for r in roots):
            return True
    if any(is_locked_handle(r, is_dir=True) for r in roots):
        return True
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.is_file(follow_symlinks=False) and is_locked_handle(e.path, is_dir=False):
                    return True
    except OSError:
        return True
    return False


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, encoding='utf-8', errors='replace')


def git_allows_delete(repo, candidate):
    """True only when Git ignores candidate AND nothing inside it is tracked, dirty, or unignored."""
    rel = candidate.relative_to(repo).as_posix()
    if git(repo, 'check-ignore', '-q', '--', rel).returncode != 0:
        return False
    tracked = git(repo, 'ls-files', '--', rel)
    if tracked.returncode != 0 or tracked.stdout.strip():
        return False
    status = git(repo, 'status', '--porcelain', '--untracked-files=all', '--', rel)
    if status.returncode != 0 or status.stdout.strip():
        return False
    return True


def is_installer(rel_parts, name):
    low = name.lower()
    if any(fnmatch.fnmatch(low, pat) for pat in INSTALLER_PATTERNS):
        return True
    if low.endswith('.jar') and not low.endswith(('-sources.jar', '-javadoc.jar')):
        if any(part.lower() in RELEASE_JAR_DIRS for part in rel_parts):
            return True
    return False


def is_one_of_a_kind(rel_parts, name):
    low = name.lower()
    if low == 'level.dat':  # a Minecraft world; only the one the game tests make for themselves can go
        return 'gametest' not in (part.lower() for part in rel_parts)
    return any(part.lower() in KEPT_DIRS for part in rel_parts) or any(fnmatch.fnmatch(low, pat) for pat in KEPT_FILES)


def in_build_output(path, temps=()):
    """Whether this lies in something a cleanup may take, now or later."""
    return any(under(path, os.path.realpath(temp)) for temp in (tempfile.gettempdir(), *temps)) or any(recognise_build_dir(parent) for parent in Path(path).parents)


class Archive:
    """Installers that are kept somewhere else, byte for byte. Looked up anew for every scan, so nothing is remembered that may be gone."""

    def __init__(self, folders, temps=()):
        self.folders, self.temps = [str(folder) for folder in folders], [str(temp) for temp in temps]

    @staticmethod
    def _sum(path):
        try:
            with open(path, 'rb') as file:
                return hashlib.file_digest(file, 'sha256').hexdigest()
        except OSError:
            return None

    def _files(self, size):
        for folder in self.folders:
            # A junction may lead back to where the original lies, so only real places count.
            for cur, dirs, files in os.walk(os.path.realpath(folder)):
                dirs[:] = [name for name in dirs if name != '.git' and not is_link(os.path.join(cur, name))]
                for name in files:
                    file = os.path.join(cur, name)
                    try:
                        if not is_link(file) and os.path.getsize(file) == size:
                            yield file
                    except OSError:
                        continue

    def has(self, path, size):
        if not size or not self.folders:
            return False
        own = None
        for file in self._files(size):
            try:
                if os.path.samefile(file, path) or in_build_output(file, self.temps):
                    continue
            except OSError:
                continue
            own = own or self._sum(path)
            if own is None:
                return False
            if self._sum(file) == own:
                return True
        return False


def archives(named=()):
    listed = []
    try:
        listed = [line.strip() for line in ARCHIVES_FILE.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    except OSError:
        pass
    return [folder for folder in (*named, *listed) if os.path.isdir(folder)]


def inspect_tree(root, archive=None):
    """Single-pass scan without following links. Returns (actual_bytes, logical_bytes, newest_mtime, why it has to stay or None)."""
    if is_link(root):
        return 0, 0, time.time(), 'is a link or unreadable'
    actual = logical = 0
    try:
        newest = os.lstat(root).st_mtime
    except OSError:
        return 0, 0, time.time(), 'is a link or unreadable'
    stays = None
    stack = [(str(root), ())]
    while stack:
        cur, parts = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        stays = 'has something unreadable'
                        continue
                    if e.name == '.git':
                        stays = 'has a repository inside'
                    if stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & REPARSE_POINT):
                        stays = 'contains link/junction'
                        continue
                    if st.st_mtime > newest:
                        newest = st.st_mtime
                    if e.is_dir(follow_symlinks=False):
                        stack.append((e.path, (*parts, e.name)))
                    else:
                        logical += st.st_size
                        if os.name == 'nt' and (getattr(st, 'st_file_attributes', 0) & SPARSE_FILE):
                            ds = _win_disk_size(e.path)
                            actual += ds if ds is not None else st.st_size
                        else:
                            actual += st.st_size
                        if is_installer(parts, e.name) and not (archive and archive.has(e.path, st.st_size)):
                            stays = 'contains installer'
                        elif is_one_of_a_kind(parts, e.name):
                            stays = 'contains a world, evidence or a database'
        except OSError:
            stays = 'has something unreadable'
    return actual, logical, newest, stays


def recognise_build_dir(path):
    """The kind of build output this certainly is, else None."""
    if path.name.endswith(ASIDE):
        return 'leftover'  # set aside by a run that was cut off
    if path.name == 'target' and (path / 'CACHEDIR.TAG').is_file():
        return 'cargo'
    if path.name == 'build' and any((path.parent / marker).is_file() for marker in GRADLE_MARKERS):
        return 'gradle'
    if path.name == 'obj' and (path / 'project.assets.json').is_file():
        return 'dotnet'
    return None


def is_excluded(path, excludes):
    return any(under(path, ex) for ex in excludes)


SKIP_CHECKOUT_SEARCH = SKIP_WALK | {'node_modules', 'target', 'build', 'artifacts', 'bin', 'obj', '.gradle', '.cargo', 'dist', 'out'}


def find_checkouts(roots, excludes, max_depth=3):
    """Walk roots (up to max_depth) without following links to find Git checkouts."""
    repos = []
    for root in roots:
        root = Path(root)
        if not root.is_dir() or is_link(root) or is_excluded(root, excludes):
            continue
        stack = [(root, 0)]
        while stack:
            cur, depth = stack.pop()
            if is_link(cur) or is_excluded(cur, excludes):
                continue
            if (cur / '.git').exists():
                repos.append(cur)
                continue
            if depth >= max_depth:
                continue
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        if e.is_dir(follow_symlinks=False) and e.name not in SKIP_CHECKOUT_SEARCH:
                            p = Path(e.path)
                            if not is_link(p) and not is_excluded(p, excludes):
                                stack.append((p, depth + 1))
            except OSError:
                pass
    return repos


def find_repo_candidates(repo, excludes):
    """Find recognised build directories inside one checkout, each with the innermost checkout that holds it."""
    found = []
    stack = [(repo, 0, repo)]
    while stack:
        cur, depth, repo = stack.pop()
        if (cur / '.git').exists():
            repo = cur
        if depth > 5:
            continue
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            if not e.is_dir(follow_symlinks=False) or e.name in SKIP_WALK:
                continue
            p = Path(e.path)
            if is_link(p) or is_excluded(p, excludes):
                continue
            kind = recognise_build_dir(p)
            if kind:
                found.append((p, None if kind == 'leftover' else repo, kind))
                continue  # never descend into a build dir
            stack.append((p, depth + 1, repo))
    return found


def find_temp_candidates(temp_dir, excludes, max_depth=5):
    """Cargo targets in the temp folder and in what old agent sessions left there. A note or a script beside them is never a candidate."""
    found = []
    stack = [(Path(temp_dir), 0)]
    while stack:
        cur, depth = stack.pop()
        if is_link(cur) or is_excluded(cur, excludes):
            continue
        if depth and (cur / 'CACHEDIR.TAG').is_file() and ((cur / '.rustc_info.json').is_file() or (cur / 'debug').is_dir() or (cur / 'release').is_dir()):
            found.append((cur, None, 'temp-cargo'))
            continue
        # Checkouts are asked through Git. Below the top only the sessions are worth walking.
        if depth and (cur / '.git').exists() or depth >= max_depth or depth == 1 and not (cur.name == 'claude'):
            continue
        try:
            stack += [(Path(e.path), depth + 1) for e in os.scandir(cur) if e.is_dir(follow_symlinks=False)]
        except OSError:
            pass
    return found


def remove_tree(root):
    """Remove files and directories bottom-up without following links; skip locked files."""
    if is_link(root):
        return 0, 1
    freed = skipped = 0
    dirs = []
    stack = [str(root)]
    while stack:
        cur = stack.pop()
        if is_link(Path(cur)):
            skipped += 1
            continue
        dirs.append(cur)
        try:
            with os.scandir(cur) as it:
                for e in it:
                    p = e.path
                    if is_link(Path(p)):
                        skipped += 1
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(p)
                    else:
                        try:
                            st = e.stat(follow_symlinks=False)
                            sz = st.st_size
                            if os.name == 'nt' and (getattr(st, 'st_file_attributes', 0) & SPARSE_FILE):
                                ds = _win_disk_size(p)
                                sz = ds if ds is not None else sz
                            try:
                                os.unlink(p)
                            except PermissionError:
                                os.chmod(p, 0o700)
                                os.unlink(p)
                            freed += sz
                        except OSError:
                            skipped += 1
        except OSError:
            skipped += 1
    for d in reversed(dirs):
        try:
            os.rmdir(d)
        except OSError:
            skipped += 1
    return freed, skipped


def plan(roots, temp_dir=None, age_hours=48.0, max_gb=40.0, grace_minutes=720.0, excludes=(), now=None, archive=None):
    """Evaluate all candidates. Returns dict with 'remove', 'keep', 'total_bytes', 'remove_bytes'."""
    now = time.time() if now is None else now
    base_excludes = [norm(ex) for ex in excludes]
    local_app = os.environ.get('LOCALAPPDATA')
    if local_app:
        base_excludes.append(norm(Path(local_app) / 'LinkraCI'))
    exes = running_exes()

    raw = []
    for repo in find_checkouts(roots, base_excludes):
        raw.extend(find_repo_candidates(repo, base_excludes))
    if temp_dir:
        raw.extend(find_temp_candidates(temp_dir, base_excludes))
        for repo in find_checkouts([Path(temp_dir) / 'claude'], base_excludes, max_depth=4):
            raw.extend(find_repo_candidates(repo, base_excludes))

    eligible, kept = [], []
    for path, repo, kind in raw:
        if repo is not None and not git_allows_delete(repo, path):
            kept.append({'path': str(path), 'kind': kind, 'bytes': 0, 'reason': 'not ignored or has tracked/dirty files'})
            continue
        actual, logical, newest, stays = inspect_tree(path, archive)
        item = {'path': str(path), 'kind': kind, 'bytes': actual, 'logical_bytes': logical, 'age_hours': round((now - newest) / 3600, 1), 'newest': newest, 'archive': archive}
        if stays:
            kept.append({**item, 'reason': stays})
        elif folder_in_use(path, repo, exes):
            kept.append({**item, 'reason': 'in use'})
        else:
            eligible.append((newest, item))

    # First pass: age threshold
    to_remove, remaining = [], []
    for newest, item in eligible:
        if (now - newest) >= age_hours * 3600:
            to_remove.append({**item, 'reason': f"older than {age_hours:g}h"})
        else:
            remaining.append((newest, item))

    # Second pass: total size cap (oldest first, never what was built within the grace period)
    cap_bytes = max_gb * 1024**3
    kept_bytes = sum(i['bytes'] for i in kept)
    rem_bytes = sum(i['bytes'] for _, i in remaining)
    remaining.sort(key=lambda pair: pair[0])  # oldest first
    for newest, item in remaining:
        if kept_bytes + rem_bytes > cap_bytes and (now - newest) >= grace_minutes * 60:
            to_remove.append({**item, 'reason': f"over {max_gb:g} GB cap"})
            rem_bytes -= item['bytes']
        else:
            kept.append({**item, 'reason': 'recent'})

    to_remove.sort(key=lambda i: -i['bytes'])
    total_bytes = sum(i['bytes'] for i in to_remove) + sum(i['bytes'] for i in kept)
    return {'remove': to_remove, 'keep': kept, 'total_bytes': total_bytes, 'remove_bytes': sum(i['bytes'] for i in to_remove)}


def set_aside(item):
    """Renames it, which fails while a build has a file open in there, and looks again. A build that starts now makes a fresh folder."""
    path = Path(item['path'])
    aside = path if item['kind'] == 'leftover' else path.with_name(path.name + ASIDE)
    try:
        if aside != path:
            os.rename(path, aside)
    except OSError:
        return None
    _, _, newest, stays = inspect_tree(aside, item.get('archive'))
    if stays or aside != path and newest != item['newest']:
        try:
            if aside != path:
                os.rename(aside, path)
        except OSError:
            pass  # a new build is already there; what is set aside waits for the age limit
        return None
    return aside


def execute(planned, apply=False):
    """Apply (or print dry-run of) a plan. Returns (freed_bytes, removed_list)."""
    removed, freed_total = [], 0
    for item in planned['remove']:
        gb = item['bytes'] / (1024**3)
        if apply:
            aside = set_aside(item)
            if aside is None:
                print(f"KEPT, in use since the scan: {item['path']}")
                continue
            freed, skipped = remove_tree(aside)
            freed_total += freed
            note = f' (skipped {skipped} locked)' if skipped else ''
            print(f"REMOVED {freed / (1024**3):6.2f} GB  [{item['kind']}] {item['path']}  ({item['reason']}){note}")
            removed.append({**item, 'freed_bytes': freed, 'skipped': skipped})
        else:
            print(f"WOULD REMOVE {gb:6.2f} GB  [{item['kind']}] {item['path']}  ({item['reason']})")
    tag = 'Freed' if apply else 'Would free'
    total = freed_total if apply else planned['remove_bytes']
    print(f"{tag}: {total / (1024**3):.2f} GB across {len(removed) if apply else len(planned['remove'])} folders (kept {len(planned['keep'])})")
    return total, removed


def run_auto(args):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = STATE_DIR / 'disk-prune.stamp'
    if stamp.exists() and (time.time() - stamp.stat().st_mtime) < AUTO_INTERVAL_SECONDS:
        return 0
    lock = STATE_DIR / 'disk-prune.lock'
    with lock.open('a+b') as f:
        try:
            if os.name == 'nt':
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        roots = args.roots or [str(Path.home() / 'Code')]
        temp_dir = args.temp or tempfile.gettempdir()
        planned = plan(roots, temp_dir=temp_dir, age_hours=args.age_hours,
                       max_gb=args.max_gb, grace_minutes=args.grace_minutes, excludes=args.exclude, archive=Archive(archives(args.archive), [temp_dir] if temp_dir else ()))
        freed, removed = execute(planned, apply=True)
        stamp.write_text(str(int(time.time())), encoding='utf-8')
        log = STATE_DIR / 'disk-prune.log'
        with log.open('a', encoding='utf-8') as lf:
            lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} freed={freed / (1024**3):.2f}GB folders={len(removed)}\n")
            lf.writelines(f"  {item['freed_bytes'] / (1024**3):.2f} GB  {item['path']}\n" for item in removed)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('roots', nargs='*', help='roots to scan for Git checkouts (default: ~/Code)')
    parser.add_argument('--temp', help='temp directory to also scan (default: system TEMP when no roots are given)')
    parser.add_argument('--age-hours', type=float, default=48.0)
    parser.add_argument('--max-gb', type=float, default=40.0)
    parser.add_argument('--grace-minutes', type=float, default=720.0)
    parser.add_argument('--exclude', action='append', default=[])
    parser.add_argument('--archive', action='append', default=[], help='folder with copies of installers that are kept')
    parser.add_argument('--apply', action='store_true', help='actually delete (default is dry run)')
    parser.add_argument('--auto', action='store_true', help='rate-limited background run for SessionStart')
    args = parser.parse_args(argv)
    if args.auto:
        return run_auto(args)
    roots = args.roots or [str(Path.home() / 'Code')]
    temp_dir = args.temp if args.temp is not None else (None if args.roots else tempfile.gettempdir())
    planned = plan(roots, temp_dir=temp_dir, age_hours=args.age_hours,
                   max_gb=args.max_gb, grace_minutes=args.grace_minutes, excludes=args.exclude, archive=Archive(archives(args.archive), [temp_dir] if temp_dir else ()))
    execute(planned, apply=args.apply)
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

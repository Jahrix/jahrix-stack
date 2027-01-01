"""Find and remove rebuildable agent build output. Dry run by default; pass --apply to delete.

  disk.py [ROOT ...] [--temp DIR] [--age-hours 48] [--node-age-days 7] [--max-gb 25]
          [--exclude PATH ...] [--apply] [--auto]
"""
import argparse
import ctypes
from ctypes import wintypes
import fnmatch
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
GRADLE_MARKERS = ('build.gradle', 'build.gradle.kts', 'settings.gradle', 'settings.gradle.kts', 'gradlew', 'gradlew.bat')
DOTNET_EXTS = ('.csproj', '.fsproj', '.vbproj', '.sln', '.slnx')
INSTALLER_PATTERNS = ('*setup*.exe', '*.msi')
RELEASE_JAR_DIRS = {'libs', 'release', 'dist'}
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


def inspect_tree(root):
    """Single-pass scan without following links. Returns (actual_bytes, logical_bytes, newest_mtime, has_link, has_installer)."""
    if is_link(root):
        return 0, 0, time.time(), True, False
    actual = logical = 0
    try:
        newest = os.lstat(root).st_mtime
    except OSError:
        return 0, 0, time.time(), True, False
    has_link = has_installer = False
    stack = [(str(root), ())]
    while stack:
        cur, parts = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & REPARSE_POINT):
                        has_link = True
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
                        if not has_installer and is_installer(parts, e.name):
                            has_installer = True
        except OSError:
            pass
    return actual, logical, newest, has_link, has_installer


def _has_any_ext(folder, exts):
    try:
        with os.scandir(folder) as it:
            return any(e.is_file(follow_symlinks=False) and e.name.lower().endswith(exts) for e in it)
    except OSError:
        return False


def _repo_has_dotnet(repo):
    if _has_any_ext(repo, DOTNET_EXTS) or (repo / 'Directory.Build.props').is_file():
        return True
    try:
        for e in os.scandir(repo):
            if e.is_dir(follow_symlinks=False) and e.name not in SKIP_WALK and not is_link(Path(e.path)):
                if _has_any_ext(e.path, DOTNET_EXTS):
                    return True
    except OSError:
        pass
    return False


def recognise_build_dir(path, repo):
    """Return build kind string if path is a recognised build output directory, else None."""
    name = path.name.lower()
    parent = path.parent
    if name == 'target':
        return 'cargo' if (path / 'CACHEDIR.TAG').is_file() else None
    if name == 'build':
        if any((parent / m).is_file() for m in GRADLE_MARKERS) or any((repo / m).is_file() for m in GRADLE_MARKERS):
            return 'gradle'
        return None
    if name in ('bin', 'obj'):
        if _has_any_ext(parent, DOTNET_EXTS):
            return 'dotnet'
        if name == 'obj' and (path / 'project.assets.json').is_file():
            return 'dotnet'
        if name == 'bin' and (parent / 'obj').is_dir() and (parent / 'obj' / 'project.assets.json').is_file():
            return 'dotnet'
        return None
    if name == 'artifacts':
        return 'dotnet' if _repo_has_dotnet(repo) else None
    if name == 'node_modules':
        return 'node' if (parent / 'package.json').is_file() else None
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
    """Find recognised, Git-ignored build directories inside one checkout."""
    found = []
    stack = [(repo, 0)]
    while stack:
        cur, depth = stack.pop()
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
            kind = recognise_build_dir(p, repo)
            if kind:
                found.append((p, repo, kind))
                continue  # never descend into a build dir
            stack.append((p, depth + 1))
    return found


def _session_has_work(session_dir):
    """True if a %TEMP%\\claude session dir has dirty/unpushed git repos or non-probe hand-written files."""
    if session_dir.name.startswith('fswatch-probe-'):
        return False
    stack = [(session_dir, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > 4 or is_link(cur):
            continue
        if (cur / '.git').exists():
            st = git(cur, 'status', '--porcelain')
            unp = git(cur, 'log', '--branches', '--not', '--remotes', '--oneline')
            if st.returncode != 0 or st.stdout.strip() or unp.returncode != 0 or unp.stdout.strip():
                return True
            continue
        try:
            with os.scandir(cur) as it:
                for e in it:
                    p = Path(e.path)
                    if e.is_dir(follow_symlinks=False):
                        if not is_link(p):
                            stack.append((p, depth + 1))
                    elif depth == 0:
                        return True  # stray hand-written file at session root
        except OSError:
            return True
    return False


def find_temp_candidates(temp_dir, excludes):
    """Find standalone Cargo target caches and safe old %TEMP%\\claude session folders."""
    found = []
    temp = Path(temp_dir)
    if not temp.is_dir() or is_link(temp):
        return found
    try:
        entries = list(os.scandir(temp))
    except OSError:
        return found
    for e in entries:
        if not e.is_dir(follow_symlinks=False):
            continue
        p = Path(e.path)
        if is_link(p) or is_excluded(p, excludes):
            continue
        if (p / 'CACHEDIR.TAG').is_file() and ((p / '.rustc_info.json').is_file() or (p / 'debug').is_dir() or (p / 'release').is_dir()):
            found.append((p, None, 'temp-cargo'))
    claude = temp / 'claude'
    if claude.is_dir() and not is_link(claude) and not is_excluded(claude, excludes):
        try:
            for e in os.scandir(claude):
                if not e.is_dir(follow_symlinks=False):
                    continue
                p = Path(e.path)
                if is_link(p) or is_excluded(p, excludes):
                    continue
                found.append((p, None, 'temp-claude'))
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


def plan(roots, temp_dir=None, age_hours=48.0, node_age_days=7.0, max_gb=25.0, grace_minutes=60.0, excludes=(), now=None):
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

    eligible, kept = [], []
    for path, repo, kind in raw:
        if repo is not None and not git_allows_delete(repo, path):
            kept.append({'path': str(path), 'kind': kind, 'bytes': 0, 'reason': 'not ignored or has tracked/dirty files'})
            continue
        actual, logical, newest, has_link, has_installer = inspect_tree(path)
        item = {'path': str(path), 'kind': kind, 'bytes': actual, 'logical_bytes': logical, 'age_hours': round((now - newest) / 3600, 1)}
        if has_link:
            kept.append({**item, 'reason': 'contains link/junction'})
        elif has_installer:
            kept.append({**item, 'reason': 'contains installer'})
        elif folder_in_use(path, repo, exes):
            kept.append({**item, 'reason': 'in use'})
        elif kind == 'temp-claude' and _session_has_work(path):
            kept.append({**item, 'reason': 'has dirty/unpushed git repo or files'})
        else:
            eligible.append((newest, item))

    # First pass: age threshold
    to_remove, remaining = [], []
    for newest, item in eligible:
        limit_hours = node_age_days * 24.0 if item['kind'] == 'node' else age_hours
        if (now - newest) >= limit_hours * 3600:
            to_remove.append({**item, 'reason': f"older than {limit_hours:g}h"})
        else:
            remaining.append((newest, item))

    # Second pass: total size cap (prune oldest remaining eligible non-node items past grace period)
    cap_bytes = max_gb * 1024**3
    kept_bytes = sum(i['bytes'] for i in kept)
    rem_bytes = sum(i['bytes'] for _, i in remaining)
    remaining.sort(key=lambda pair: pair[0])  # oldest first
    for newest, item in remaining:
        if item['kind'] != 'node' and kept_bytes + rem_bytes > cap_bytes and (now - newest) >= grace_minutes * 60:
            to_remove.append({**item, 'reason': f"over {max_gb:g} GB cap"})
            rem_bytes -= item['bytes']
        else:
            kept.append({**item, 'reason': 'recent'})

    to_remove.sort(key=lambda i: -i['bytes'])
    total_bytes = sum(i['bytes'] for i in to_remove) + sum(i['bytes'] for i in kept)
    return {'remove': to_remove, 'keep': kept, 'total_bytes': total_bytes, 'remove_bytes': sum(i['bytes'] for i in to_remove)}


def execute(planned, apply=False):
    """Apply (or print dry-run of) a plan. Returns (freed_bytes, removed_list)."""
    removed, freed_total = [], 0
    for item in planned['remove']:
        gb = item['bytes'] / (1024**3)
        if apply:
            freed, skipped = remove_tree(Path(item['path']))
            freed_total += freed
            note = f' (skipped {skipped} locked)' if skipped else ''
            print(f"REMOVED {freed / (1024**3):6.2f} GB  [{item['kind']}] {item['path']}  ({item['reason']}){note}")
            removed.append({**item, 'freed_bytes': freed, 'skipped': skipped})
        else:
            print(f"WOULD REMOVE {gb:6.2f} GB  [{item['kind']}] {item['path']}  ({item['reason']})")
    tag = 'Freed' if apply else 'Would free'
    total = freed_total if apply else planned['remove_bytes']
    print(f"{tag}: {total / (1024**3):.2f} GB across {len(planned['remove'])} folders (kept {len(planned['keep'])})")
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
        planned = plan(roots, temp_dir=temp_dir, age_hours=args.age_hours, node_age_days=args.node_age_days,
                       max_gb=args.max_gb, excludes=args.exclude)
        freed, removed = execute(planned, apply=True)
        stamp.write_text(str(int(time.time())), encoding='utf-8')
        log = STATE_DIR / 'disk-prune.log'
        with log.open('a', encoding='utf-8') as lf:
            lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} freed={freed / (1024**3):.2f}GB folders={len(removed)}\n")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('roots', nargs='*', help='roots to scan for Git checkouts (default: ~/Code)')
    parser.add_argument('--temp', help='temp directory to also scan (default: system TEMP when no roots are given)')
    parser.add_argument('--age-hours', type=float, default=48.0)
    parser.add_argument('--node-age-days', type=float, default=7.0)
    parser.add_argument('--max-gb', type=float, default=25.0)
    parser.add_argument('--grace-minutes', type=float, default=60.0)
    parser.add_argument('--exclude', action='append', default=[])
    parser.add_argument('--apply', action='store_true', help='actually delete (default is dry run)')
    parser.add_argument('--auto', action='store_true', help='rate-limited background run for SessionStart')
    args = parser.parse_args(argv)
    if args.auto:
        return run_auto(args)
    roots = args.roots or [str(Path.home() / 'Code')]
    temp_dir = args.temp if args.temp is not None else (None if args.roots else tempfile.gettempdir())
    planned = plan(roots, temp_dir=temp_dir, age_hours=args.age_hours, node_age_days=args.node_age_days,
                   max_gb=args.max_gb, grace_minutes=args.grace_minutes, excludes=args.exclude)
    execute(planned, apply=args.apply)
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

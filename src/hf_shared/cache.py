"""Finding and measuring Hugging Face hub caches on disk."""

from __future__ import annotations

import os
import pwd
import re
from pathlib import Path

REPO_RE = re.compile(r"(models|datasets|spaces)--.+")
PRUNE = {".git", "node_modules", "__pycache__", ".Trash", ".cache", ".locks"}


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1000
    return ""


def owner(path: Path) -> str:
    try:
        return pwd.getpwuid(path.lstat().st_uid).pw_name
    except (OSError, KeyError):
        return "?"


def is_dir(path: Path) -> bool:
    """Path.is_dir that treats an unreadable parent as missing instead of raising."""
    try:
        return path.is_dir()
    except PermissionError:
        return False


def same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def mount_of(path: Path) -> tuple[str, str, set[str]]:
    """(mount point, filesystem type, mount options) holding path, from /proc/mounts."""
    real = os.path.realpath(path)
    best: tuple[str, str, set[str]] = ("/", "?", set())
    try:
        with open("/proc/mounts") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 4:
                    continue
                mnt = parts[1].replace("\\040", " ")
                inside = real == mnt or real.startswith(mnt.rstrip("/") + "/")
                if inside and len(mnt) >= len(best[0]):
                    best = (mnt, parts[2], set(parts[3].split(",")))
    except OSError:
        pass
    return best


def last_used(repo: Path) -> float:
    """Newest read or write time of any file in the repo's snapshots.

    Loading a model reads (or mmaps) its files, which updates their access time unless
    the filesystem is mounted noatime; relatime records it at most once a day.
    """
    newest = 0.0
    for f in snapshot_files(repo):
        try:
            st = f.stat()
        except OSError:
            continue
        newest = max(newest, st.st_atime, st.st_mtime)
    if not newest:
        try:
            newest = repo.stat().st_mtime
        except OSError:
            pass
    return newest


def is_repo_dir(p: Path) -> bool:
    return REPO_RE.fullmatch(p.name) is not None and p.is_dir() and not p.is_symlink()


def repo_dirs(cache: Path) -> list[Path]:
    try:
        return sorted(p for p in cache.iterdir() if is_repo_dir(p))
    except OSError:
        return []


def resolve_cache(path: Path) -> Path:
    """Accept either an HF_HOME (containing hub/) or a hub cache directory."""
    if not repo_dirs(path) and repo_dirs(path / "hub"):
        return path / "hub"
    return path


def repo_dir_name(repo_id: str) -> str:
    """Map org/name, model/org/name or models--org--name to the cache directory name."""
    if REPO_RE.fullmatch(repo_id):
        return repo_id
    parts = repo_id.split("/")
    kind = "models"
    if len(parts) == 3:
        kind = {"model": "models", "dataset": "datasets", "space": "spaces"}.get(parts[0], parts[0])
        parts = parts[1:]
    return "--".join([kind, *parts])


def snapshot_files(repo: Path):
    """Yield every file entry (usually a symlink into blobs/) in the repo's snapshots."""
    snaps = repo / "snapshots"
    if not snaps.is_dir():
        return
    for root, dirs, files in os.walk(snaps):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            yield Path(root, name)


def repo_size(repo: Path) -> int:
    """Bytes of distinct blobs referenced by any snapshot."""
    seen, total = set(), 0
    for f in snapshot_files(repo):
        try:
            st = f.stat()
        except OSError:
            continue
        if (st.st_dev, st.st_ino) not in seen:
            seen.add((st.st_dev, st.st_ino))
            total += st.st_size
    return total


def repo_owner(repo: Path) -> str:
    """Who downloaded the repo: the owner of its largest file.

    The repo directory is no guide, since an admin migration creates it as root, but
    hardlinked blobs keep the owner of the original download.
    """
    largest = None
    for f in snapshot_files(repo):
        try:
            st = f.stat()
        except OSError:
            continue
        if largest is None or st.st_size > largest.st_size:
            largest = st
    if largest is None:
        return owner(repo)
    try:
        return pwd.getpwuid(largest.st_uid).pw_name
    except KeyError:
        return str(largest.st_uid)


def walk_limited(top: Path, max_depth: int):
    """os.walk with a depth limit; yields (dir, subdir names) and lets callers prune."""
    top_depth = len(top.parts)
    for root, dirs, _ in os.walk(top, onerror=lambda e: None):
        r = Path(root)
        if len(r.parts) - top_depth >= max_depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in PRUNE]
        yield r, dirs


def find_caches(tops: list[Path], max_depth: int, exclude: Path | None) -> list[Path]:
    caches = []
    for top in tops:
        if not is_dir(top):
            continue
        for root, dirs in walk_limited(top, max_depth):
            if exclude is not None and same_path(root, exclude):
                dirs[:] = []
                continue
            if any(REPO_RE.fullmatch(d) for d in dirs):
                caches.append(root)
                dirs[:] = [d for d in dirs if not REPO_RE.fullmatch(d) and d != "blobs"]
    return caches


def search_tops(roots: list[Path]) -> list[Path]:
    """roots plus the default HF_HOME of every home under them.

    The walk prunes .cache, which is where most personal caches live
    (~/.cache/huggingface), so those are added explicitly.
    """
    tops = list(roots)
    for r in roots:
        tops.append(r / ".cache" / "huggingface")
        if is_dir(r):
            tops.extend(r.glob("*/.cache/huggingface"))
    return list(dict.fromkeys(tops))

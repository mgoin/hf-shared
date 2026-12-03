"""hf-shared rm: delete repos from a hub cache without needing the `hf` CLI (e.g. under sudo)."""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

from hf_shared.cache import REPO_RE, human, repo_dir_name, repo_size, snapshot_files
from hf_shared.config import load_conf


def blob_targets(repo: Path) -> set[Path]:
    """Real paths of the files the repo's snapshots point at."""
    targets = set()
    for f in snapshot_files(repo):
        if f.is_symlink():
            targets.add(Path(os.path.normpath(f.parent / os.readlink(f))))
    return targets


def resolve_target(arg: str, shared: Path) -> Path | None:
    """A repo directory path, or a repo id (org/name, model/org/name) in the shared cache."""
    p = Path(arg).expanduser()
    if p.exists() or p.is_symlink():
        return p
    if "/" in arg and not arg.startswith(("/", ".", "~")):
        return shared / repo_dir_name(arg)
    return p


def remove_repo(repo: Path) -> int:
    """Delete one repo and anything only it used; return the bytes it referenced."""
    cache = repo.parent
    size = repo_size(repo)
    # hub 2.x keeps one blob store for the whole cache; find this repo's entries in it first.
    shared_blobs = {t for t in blob_targets(repo) if t.parent == cache / "blobs"}
    shutil.rmtree(repo)
    shutil.rmtree(cache / ".locks" / repo.name, ignore_errors=True)
    if shared_blobs:
        still_used = set()
        for other in cache.iterdir():
            if REPO_RE.fullmatch(other.name) and other.is_dir() and not other.is_symlink():
                still_used |= blob_targets(other)
        for blob in shared_blobs - still_used:
            blob.unlink(missing_ok=True)
    return size


def run(args: argparse.Namespace) -> int:
    shared = Path(load_conf()["HF_SHARED_CACHE"])
    rc = 0
    total = 0
    for arg in args.repos:
        repo = resolve_target(arg, shared)
        if repo is None or not REPO_RE.fullmatch(repo.name):
            print(f"skipping {arg}: not a models--/datasets--/spaces-- repo directory")
            rc = 1
            continue
        if repo.is_symlink() or not repo.is_dir():
            print(f"skipping {repo}: no such repo directory")
            rc = 1
            continue
        try:
            size = remove_repo(repo)
        except PermissionError as e:
            print(f"skipping {repo}: {e.strerror} (another user's cache needs sudo)")
            rc = 1
            continue
        total += size
        print(f"removed {repo} ({human(size)})")
    if total:
        # Hardlinked copies elsewhere (e.g. after migrate --keep-source) keep their data.
        print(f"freed up to {human(total)}")
    return rc

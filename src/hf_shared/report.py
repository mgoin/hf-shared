"""hf-shared report: what is cached where, what is duplicated, and what nobody uses."""

from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict
from pathlib import Path

from hf_shared.cache import (
    find_caches,
    human,
    is_dir,
    last_used,
    mount_of,
    owner,
    repo_dirs,
    repo_owner,
    repo_size,
    same_path,
    search_tops,
)
from hf_shared.config import load_conf

KINDS = {"models": "model", "datasets": "dataset", "spaces": "space"}


def repo_id(dir_name: str) -> str:
    """models--org--name -> model/org/name, the form `hf cache rm` takes."""
    kind, _, rest = dir_name.partition("--")
    return f"{KINDS.get(kind, kind)}/{rest.replace('--', '/')}"


def day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def print_stale(caches: list[Path], shared: Path, days: int, top: int) -> None:
    cutoff = time.time() - days * 86400
    for mnt in sorted({mount_of(c)[0] for c in caches}):
        if "noatime" in mount_of(Path(mnt))[2]:
            print(
                f"\nWARNING: {mnt} is mounted noatime, so loading a model there is not recorded "
                "and repos only count as used when written. Remount it with relatime for "
                "accurate results."
            )

    rows = []
    for cache in caches:
        for repo in repo_dirs(cache):
            used = last_used(repo)
            if used < cutoff:
                rows.append((repo_size(repo), used, repo_owner(repo), repo, cache))
    rows.sort(key=lambda r: r[0], reverse=True)

    total = sum(r[0] for r in rows)
    print(f"\nrepos nobody has read or written in {days}+ days: {len(rows)}, using {human(total)}")
    for size, used, who, repo, cache in rows[:top]:
        tag = "  <- shared" if same_path(cache, shared) else ""
        print(f"  {human(size):>9}  {day(used)}  {who:<12} {repo_id(repo.name):<55} {cache}{tag}")
    if len(rows) > top:
        print(f"  ... and {len(rows) - top} more (--top to show them)")

    by_owner: dict[str, list[int]] = defaultdict(list)
    for size, _, who, _, _ in rows:
        by_owner[who].append(size)
    if by_owner:
        ranked = sorted(by_owner.items(), key=lambda kv: sum(kv[1]), reverse=True)
        print("\nby owner: " + ", ".join(f"{w} {human(sum(s))} ({len(s)})" for w, s in ranked))
        shown = rows[:top]
        sudo = os.geteuid() != 0 and any(
            not os.access(cache, os.W_OK | os.X_OK) for *_, cache in shown
        )
        paths = " \\\n    ".join(str(repo) for *_, repo, _ in shown)
        print("\ndelete the ones listed above with:")
        print(f"  {'sudo ' if sudo else ''}hf-shared rm \\\n    {paths}")


def run(args: argparse.Namespace) -> int:
    conf = load_conf()
    shared = Path(conf["HF_SHARED_CACHE"])
    roots = [Path(r) for r in (args.root or conf["SCAN_ROOTS"].split())]
    caches = find_caches(search_tops(roots), 5, exclude=None)
    if is_dir(shared) and not any(same_path(c, shared) for c in caches):
        caches.insert(0, shared)

    by_repo = defaultdict(list)
    per_cache = []
    for cache in caches:
        total = 0
        for repo in repo_dirs(cache):
            size = repo_size(repo)
            total += size
            by_repo[repo.name].append((size, cache))
        per_cache.append((total, cache))

    hint = (
        "" if os.geteuid() == 0 else " (unreadable directories are skipped; run as root to see all)"
    )
    print(f"caches found{hint}:")
    for total, cache in sorted(per_cache, reverse=True):
        tag = "  <- shared" if same_path(cache, shared) else ""
        print(f"  {human(total):>9}  {owner(cache):<22} {cache}{tag}")

    if args.stale is not None:
        print_stale(caches, shared, args.stale, args.top)
        return 0

    dups = []
    for name, copies in by_repo.items():
        sizes = sorted(s for s, _ in copies)
        # Empty stubs (refs only, no files) aren't real copies.
        if len(copies) > 1 and sum(sizes) - sizes[-1] > 0:
            dups.append((sum(sizes) - sizes[-1], name, copies))
    dups.sort(reverse=True)
    waste = human(sum(d[0] for d in dups))
    print(f"\nduplicated repos: {len(dups)}, redundant copies use {waste}")
    for extra, name, copies in dups[: args.top]:
        where = ", ".join(
            sorted({"shared" if same_path(c, shared) else owner(c) for _, c in copies})
        )
        print(f"  {human(extra):>9}  x{len(copies)}  {name:<60} {where}")

    if is_dir(shared):
        rows = []
        for repo in repo_dirs(shared):
            snaps = repo / "snapshots"
            mtime = snaps.stat().st_mtime if snaps.exists() else repo.stat().st_mtime
            rows.append((repo_size(repo), repo.name, repo_owner(repo), mtime))
        rows.sort(reverse=True)
        print("\nlargest repos in the shared cache (downloaded by, last new revision):")
        for size, name, who, mtime in rows[: args.top]:
            print(f"  {human(size):>9}  {name:<60} {who:<22} {day(mtime)}")
        print("\ndelete with: hf-shared rm <org/name>   (e.g. hf-shared rm Qwen/Qwen3-8B)")
    return 0

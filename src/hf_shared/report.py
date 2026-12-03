"""hf-shared report: duplicated repos across caches and the largest shared repos."""

from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict
from pathlib import Path

from hf_shared.cache import (
    find_caches,
    human,
    owner,
    repo_dirs,
    repo_owner,
    repo_size,
    same_path,
    search_tops,
)
from hf_shared.config import load_conf


def run(args: argparse.Namespace) -> int:
    conf = load_conf()
    shared = Path(conf["HF_SHARED_CACHE"])
    roots = [Path(r) for r in (args.root or conf["SCAN_ROOTS"].split())]
    caches = find_caches(search_tops(roots), 5, exclude=None)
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
        where = ", ".join(sorted({owner(c) for _, c in copies}))
        print(f"  {human(extra):>9}  x{len(copies)}  {name:<60} {where}")

    if shared.is_dir():
        rows = []
        for repo in repo_dirs(shared):
            snaps = repo / "snapshots"
            mtime = snaps.stat().st_mtime if snaps.exists() else repo.stat().st_mtime
            rows.append((repo_size(repo), repo.name, repo_owner(repo), mtime))
        rows.sort(reverse=True)
        print("\nlargest repos in the shared cache (downloaded by, last new revision):")
        for size, name, who, mtime in rows[: args.top]:
            day = time.strftime("%Y-%m-%d", time.localtime(mtime))
            print(f"  {human(size):>9}  {name:<60} {who:<22} {day}")
        print(f"\ndelete with: hf cache rm --cache-dir {shared} <repo id>")
    return 0

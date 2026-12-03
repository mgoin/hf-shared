"""hf-shared migrate: move personal hub caches into the shared cache.

Two passes: plan every repo first (what is new, what is already shared, which
filesystem it is on), check the plan fits, then move. Repos on the shared
cache's filesystem are hardlinked, which costs no space or time. Repos on
another filesystem need a real copy onto the shared disk, so they are only
copied with --copy; without it, only the ones already shared are freed.
"""

from __future__ import annotations

import argparse
import errno
import grp
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from hf_shared.cache import (
    human,
    mount_of,
    repo_dir_name,
    repo_dirs,
    resolve_cache,
    snapshot_files,
)
from hf_shared.config import load_conf

# Never fill the shared disk past this fraction with copied data.
RESERVE_FRACTION = 0.05


def same_filesystem(a: Path, b: Path) -> bool:
    return a.stat().st_dev == b.stat().st_dev


@dataclass
class RepoPlan:
    src: Path
    dst: Path
    same_fs: bool
    new: int  # bytes not yet in the shared cache
    dup: int  # bytes the shared cache already has
    missing: int  # dangling snapshot links in the source
    action: str  # "link" (hardlink or nothing new), "copy", or "skip"


class Migrator:
    def __init__(self, dst: Path, group: str, keep_source: bool):
        self.dst = dst
        self.keep_source = keep_source
        try:
            self.gid = grp.getgrnam(group).gr_gid
        except KeyError:
            self.gid = -1

    def fix_mode(self, path: Path) -> None:
        try:
            st = path.stat()
            if st.st_uid == os.getuid() or os.getuid() == 0:
                os.chmod(path, (st.st_mode & 0o7777) | 0o060)
                if self.gid >= 0 and st.st_gid != self.gid:
                    os.chown(path, -1, self.gid)
        except OSError as e:
            print(f"    warn: could not set permissions on {path}: {e} (the hourly repair will)")

    def place(self, src_real: Path, dst: Path, same_fs: bool) -> None:
        """Put src_real's content at dst: hardlink on the same filesystem, else copy."""
        if same_fs:
            try:
                os.link(src_real, dst)
                self.fix_mode(dst)
                return
            except FileExistsError:
                return
            except OSError as e:
                if e.errno not in (errno.EPERM, errno.EACCES, errno.EXDEV, errno.EMLINK):
                    raise
        tmp = dst.with_name(f"{dst.name}.{os.getpid()}.migrate.incomplete")
        try:
            with open(src_real, "rb") as fi, open(tmp, "xb") as fo:
                shutil.copyfileobj(fi, fo, 16 << 20)
            os.link(tmp, dst)  # publish without clobbering a concurrent download
            self.fix_mode(dst)
        except FileExistsError:
            pass
        finally:
            # Also runs on Ctrl-C, so an interrupted copy leaves no partial file behind.
            tmp.unlink(missing_ok=True)

    @staticmethod
    def blob_name(f: Path, src_repo: Path) -> str | None:
        if not f.is_symlink():
            return None
        target = Path(os.path.normpath(f.parent / os.readlink(f)))
        return target.name if target.parent == src_repo / "blobs" else None

    def plan_repo(self, src: Path, same_fs: bool, copy: bool) -> RepoPlan:
        dst = self.dst / src.name
        new = dup = missing = 0
        seen = set()
        for f in snapshot_files(src):
            rel = f.relative_to(src)
            try:
                st = f.stat()
            except OSError:
                missing += 1
                continue
            if (st.st_dev, st.st_ino) in seen:
                continue
            seen.add((st.st_dev, st.st_ino))
            name = self.blob_name(f, src)
            if os.path.exists(dst / rel) or (name and os.path.exists(dst / "blobs" / name)):
                dup += st.st_size
            else:
                new += st.st_size
        if same_fs or new == 0:
            action = "link"
        else:
            action = "copy" if copy else "skip"
        return RepoPlan(src, dst, same_fs, new, dup, missing, action)

    def apply_repo(self, p: RepoPlan) -> bool:
        src, dst = p.src, p.dst
        if p.action == "copy":
            print(f"  copying {src.name} ({human(p.new)})...", flush=True)
        for sub in ("blobs", "snapshots", "refs"):
            (dst / sub).mkdir(parents=True, exist_ok=True)

        for f in snapshot_files(src):
            out = dst / f.relative_to(src)
            if os.path.lexists(out):
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            if not f.exists():
                continue  # dangling link in the source; nothing to move
            name = self.blob_name(f, src)
            if name is None:
                self.place(f.resolve(), out, p.same_fs)
                continue
            blob = dst / "blobs" / name
            if not os.path.lexists(blob):
                self.place(f.resolve(), blob, p.same_fs)
            try:
                os.symlink(os.path.relpath(blob, out.parent), out)
            except FileExistsError:
                pass

        refs = src / "refs"
        if refs.is_dir():
            for root, _, files in os.walk(refs):
                for name in files:
                    f = Path(root, name)
                    out = dst / f.relative_to(src)
                    value = f.read_text().strip()
                    if out.exists():
                        if out.read_text().strip() != value:
                            print(
                                f"    note: kept shared {out.relative_to(self.dst)} "
                                f"(yours pointed at {value[:12]})"
                            )
                        continue
                    out.parent.mkdir(parents=True, exist_ok=True)
                    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
                    tmp.write_text(value)
                    try:
                        os.link(tmp, out)
                    except FileExistsError:
                        pass
                    finally:
                        tmp.unlink()

        broken = [
            f for f in snapshot_files(src) if f.exists() and not (dst / f.relative_to(src)).exists()
        ]
        if broken:
            print(
                f"    ERROR: {len(broken)} files of {src.name} did not land in the shared "
                f"cache, keeping source (first: {broken[0]})"
            )
            return False
        if not self.keep_source:
            try:
                shutil.rmtree(src)
                shutil.rmtree(src.parent / ".locks" / src.name, ignore_errors=True)
            except OSError as e:
                print(f"    warn: could not remove source: {e}")
                return False
        return True


def overlaps(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a in b.parents or b in a.parents


def describe_source(src: Path, n: int, same_fs: bool) -> str:
    real = Path(os.path.realpath(src))
    where = f"{src} -> {real}" if real != src else str(src)
    if same_fs:
        return f"{where}  ({n} repos; same filesystem: hardlinked, no extra space)"
    mnt, fstype, _ = mount_of(real)
    return (
        f"{where}  ({n} repos; on {fstype} at {mnt}, not the shared cache's filesystem: "
        "new data must be copied)"
    )


def run(args: argparse.Namespace) -> int:
    conf = load_conf()
    dst = Path(args.dest or conf["HF_SHARED_CACHE"])
    if not dst.is_dir() or not os.access(dst, os.W_OK | os.X_OK):
        sys.exit(f"shared cache {dst} is missing or not writable")
    only = {repo_dir_name(r) for r in args.repo} if args.repo else None
    m = Migrator(dst, conf["SHARED_GROUP"], args.keep_source)
    rc = 0

    plans: list[RepoPlan] = []
    sources: list[Path] = []
    for s in args.src:
        src = resolve_cache(Path(s).expanduser())
        if overlaps(src, dst):
            print(f"skipping {src}: overlaps the shared cache")
            rc = 1
            continue
        repos = [r for r in repo_dirs(src) if only is None or r.name in only]
        if not repos:
            print(f"skipping {src}: no models--/datasets--/spaces-- directories")
            continue
        same_fs = same_filesystem(src, dst)
        print("\n" + describe_source(src, len(repos), same_fs))
        sources.append(src)
        for repo in repos:
            p = m.plan_repo(repo, same_fs, args.copy)
            plans.append(p)
            state = "merge into existing" if p.dst.exists() else "new"
            note = {"copy": "  -> copy", "skip": "  -> left in place (needs --copy)"}.get(
                p.action, ""
            )
            broken = f"  ({p.missing} broken links skipped)" if p.missing else ""
            print(
                f"  {repo.name:<70} {state:<20} new {human(p.new):>9}  "
                f"already shared {human(p.dup):>9}{note}{broken}"
            )

    moving = [p for p in plans if p.action != "skip"]
    linked = sum(p.new for p in moving if p.action == "link")
    copied = sum(p.new for p in moving if p.action == "copy")
    freed = sum(p.dup for p in moving)
    skipped = [p for p in plans if p.action == "skip"]

    if not plans:
        return rc

    def repos(n: int) -> str:
        return f"{n} repo" if n == 1 else f"{n} repos"

    verb = "will" if args.apply else "would"
    print(f"\n{repos(len(moving))}: {verb} hardlink {human(linked)} and copy {human(copied)}")
    if freed and not args.keep_source:
        print(f"{human(freed)} is already in the shared cache and {verb} be freed from the source")
    if skipped:
        print(
            f"{repos(len(skipped))} ({human(sum(p.new for p in skipped))}) on another "
            "filesystem stay where they are; add --copy to copy them onto the shared disk"
        )

    usage = shutil.disk_usage(dst)
    reserve = int(usage.total * RESERVE_FRACTION)
    if copied and copied > usage.free - reserve:
        print(
            f"\nERROR: not enough space on {dst}: copying needs {human(copied)}, "
            f"{human(usage.free)} is free and {human(reserve)} stays in reserve. "
            "Nothing was changed; use --repo to copy fewer repos."
        )
        return 1

    if not args.apply:
        print("dry run; re-run with --apply to do it.")
        return rc

    for p in moving:
        if not m.apply_repo(p):
            rc = 1
    if not args.keep_source:
        for src in sources:
            if not repo_dirs(src):
                # Drop the source's leftovers: hub 2.x shared blob store, locks, tree caches.
                for leftover in ("blobs", ".locks"):
                    shutil.rmtree(src / leftover, ignore_errors=True)
    print("done.")
    return rc

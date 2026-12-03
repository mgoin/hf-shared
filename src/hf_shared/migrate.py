"""hf-shared migrate: move personal hub caches into the shared cache."""

from __future__ import annotations

import argparse
import errno
import grp
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path

from hf_shared.cache import (
    human,
    repo_dir_name,
    repo_dirs,
    resolve_cache,
    snapshot_files,
)
from hf_shared.config import load_conf


class Migrator:
    def __init__(
        self,
        dst: Path,
        group: str,
        apply: bool,
        keep_source: bool,
        only: set[str] | None = None,
    ):
        self.dst = dst
        self.only = only
        self.apply = apply
        self.keep_source = keep_source
        try:
            self.gid = grp.getgrnam(group).gr_gid
        except KeyError:
            self.gid = -1
        self.totals = defaultdict(int)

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
        with open(src_real, "rb") as fi, open(tmp, "xb") as fo:
            shutil.copyfileobj(fi, fo, 16 << 20)
        try:
            os.link(tmp, dst)  # publish without clobbering a concurrent download
            self.fix_mode(dst)
        except FileExistsError:
            pass
        finally:
            tmp.unlink()

    def plan(self, src: Path, dst: Path) -> tuple[int, int, int]:
        """Return (new bytes, duplicate bytes, missing files) for a repo."""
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
        return new, dup, missing

    @staticmethod
    def blob_name(f: Path, src_repo: Path) -> str | None:
        if not f.is_symlink():
            return None
        target = Path(os.path.normpath(f.parent / os.readlink(f)))
        return target.name if target.parent == src_repo / "blobs" else None

    def migrate_repo(self, src: Path) -> bool:
        dst = self.dst / src.name
        same_fs = src.stat().st_dev == self.dst.stat().st_dev
        new, dup, missing = self.plan(src, dst)
        state = "merge into existing" if dst.exists() else "new"
        print(
            f"  {src.name:<70} {state:<20} new {human(new):>9}  already shared {human(dup):>9}"
            + (f"  ({missing} broken links skipped)" if missing else "")
        )
        self.totals["new"] += new
        self.totals["dup"] += dup
        self.totals["repos"] += 1
        if not self.apply:
            return True

        for sub in ("blobs", "snapshots", "refs"):
            (dst / sub).mkdir(parents=True, exist_ok=True)

        for f in snapshot_files(src):
            rel = f.relative_to(src)
            out = dst / rel
            if os.path.lexists(out):
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            if not f.exists():
                continue  # dangling link in the source; nothing to move
            name = self.blob_name(f, src)
            if name is None:
                self.place(f.resolve(), out, same_fs)
                continue
            blob = dst / "blobs" / name
            if not os.path.lexists(blob):
                self.place(f.resolve(), blob, same_fs)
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
                f"    ERROR: {len(broken)} files did not land in the shared cache, "
                f"keeping source (first: {broken[0]})"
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

    def migrate_cache(self, src: Path) -> bool:
        repos = [r for r in repo_dirs(src) if self.only is None or r.name in self.only]
        same_fs = src.stat().st_dev == self.dst.stat().st_dev
        how = (
            "same filesystem: hardlinked, no extra space" if same_fs else "other filesystem: copied"
        )
        print(f"\n{src}  ({len(repos)} repos; {how})")
        ok = all([self.migrate_repo(r) for r in repos])
        if self.apply and not self.keep_source and ok and not repo_dirs(src):
            # Drop the source's leftovers: hub 2.x shared blob store, locks, tree caches.
            for leftover in ("blobs", ".locks"):
                shutil.rmtree(src / leftover, ignore_errors=True)
        return ok


def overlaps(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a in b.parents or b in a.parents


def run(args: argparse.Namespace) -> int:
    conf = load_conf()
    dst = Path(args.dest or conf["HF_SHARED_CACHE"])
    if not dst.is_dir() or not os.access(dst, os.W_OK | os.X_OK):
        sys.exit(f"shared cache {dst} is missing or not writable")
    only = {repo_dir_name(r) for r in args.repo} if args.repo else None
    m = Migrator(dst, conf["SHARED_GROUP"], args.apply, args.keep_source, only)
    rc = 0
    for s in args.src:
        src = resolve_cache(Path(s).expanduser())
        if overlaps(src, dst):
            print(f"skipping {src}: overlaps the shared cache")
            rc = 1
            continue
        if not repo_dirs(src):
            print(f"skipping {src}: no models--/datasets--/spaces-- directories")
            continue
        if not m.migrate_cache(src):
            rc = 1
    t = m.totals
    verb = "moved" if args.apply else "would move"
    freed = "" if args.keep_source else " and " + ("is freed" if args.apply else "would be freed")
    print(
        f"\n{t['repos']} repos: {verb} {human(t['new'])} into {dst}; "
        f"{human(t['dup'])} was already shared{freed}."
    )
    if not args.apply:
        print("dry run; re-run with --apply to do it.")
    return rc

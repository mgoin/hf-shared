"""Helpers for the shared Hugging Face hub cache.

  hf-shared doctor              check your environment and find personal caches
  hf-shared migrate SRC [...]   move personal caches into the shared cache
  hf-shared report              duplicates across caches and the largest shared repos
  hf-shared report --stale 30   repos nobody has used in 30 days
  hf-shared rm REPO [...]       delete repos (works under sudo, no hf CLI needed)

Site settings live in /etc/shared-data.conf (override with SHARED_DATA_CONF).
"""

from __future__ import annotations

import argparse

from hf_shared import __version__, doctor, migrate, report, rm


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hf-shared",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="check your environment and find personal caches")
    d.add_argument(
        "--scan",
        nargs="+",
        help="directories to search (default: ~ and <SCAN_ROOTS>/$USER)",
    )
    d.add_argument("--fast", action="store_true", help="skip computing cache sizes")
    d.set_defaults(func=doctor.run)

    m = sub.add_parser(
        "migrate", help="move personal caches into the shared cache (dry run by default)"
    )
    m.add_argument("src", nargs="+", help="hub cache dirs or HF_HOME dirs to migrate")
    m.add_argument("--apply", action="store_true", help="actually move files (default: dry run)")
    m.add_argument("--keep-source", action="store_true", help="leave the source cache in place")
    m.add_argument(
        "--copy",
        action="store_true",
        help="also copy repos from other filesystems onto the shared disk (default: only free "
        "the ones already shared)",
    )
    m.add_argument(
        "--repo",
        action="append",
        metavar="ID",
        help="only this repo, e.g. org/name or dataset/org/name (repeatable)",
    )
    m.add_argument("--dest", help="shared cache (default: HF_SHARED_CACHE from the config)")
    m.set_defaults(func=migrate.run)

    r = sub.add_parser("report", help="duplicates across caches and the largest shared repos")
    r.add_argument("--root", nargs="+", help="where to look for caches (default: SCAN_ROOTS)")
    r.add_argument("--top", type=int, default=15)
    r.add_argument(
        "--stale",
        type=int,
        metavar="DAYS",
        help="instead list repos nobody has read or written in DAYS days, largest first",
    )
    r.set_defaults(func=report.run)

    x = sub.add_parser(
        "rm", help="delete repos from a cache (what `hf cache rm` does, without needing hf)"
    )
    x.add_argument(
        "repos",
        nargs="+",
        metavar="REPO",
        help="repo directory (as report prints it), or a repo id like org/name or "
        "dataset/org/name to delete from the shared cache",
    )
    x.set_defaults(func=rm.run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)

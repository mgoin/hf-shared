"""hf-shared doctor: check one user's setup and find what they still need to migrate."""

from __future__ import annotations

import argparse
import grp
import os
import pwd
import re
from pathlib import Path

from hf_shared.cache import (
    REPO_RE,
    find_caches,
    human,
    is_dir,
    repo_dirs,
    repo_size,
    same_path,
    walk_limited,
)
from hf_shared.config import load_conf

# Older huggingface_hub creates lock files as 0644, which breaks the next user's download.
MIN_HUB = (1, 4, 0)


def parse_version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def find_hub_installs(tops: list[Path]) -> list[tuple[Path, str]]:
    found = []
    for top in tops:
        if not is_dir(top):
            continue
        for root, dirs in walk_limited(top, 7):
            if root.name == "site-packages":
                for d in dirs:
                    m = re.fullmatch(r"huggingface_hub-(.+)\.dist-info", d)
                    if m:
                        env = root.parents[2] if len(root.parents) > 2 else root
                        found.append((env, m.group(1)))
                dirs[:] = []
            elif REPO_RE.fullmatch(root.name) or (
                root.name == "pkgs" and (root.parent / "envs").is_dir()
            ):
                dirs[:] = []
    return found


def default_scan(conf: dict[str, str], user: str, home: Path) -> list[Path]:
    """The user's home plus <root>/<user> for each SCAN_ROOTS entry (e.g. /data/$USER)."""
    scan = [home]
    for root in conf["SCAN_ROOTS"].split():
        p = Path(root) / user
        if is_dir(p) and not any(same_path(p, s) for s in scan):
            scan.append(p)
    return scan


def run(args: argparse.Namespace) -> int:
    conf = load_conf()
    shared = Path(conf["HF_SHARED_CACHE"])
    group = conf["SHARED_GROUP"]
    user = pwd.getpwuid(os.getuid()).pw_name
    home = Path.home()
    bad = 0

    def ok(msg):
        print(f"  ok    {msg}")

    def warn(msg, fix=None):
        nonlocal bad
        bad += 1
        print(f"  FIX   {msg}")
        if fix:
            print(f"        -> {fix}")

    print(f"shared cache: {shared}")
    try:
        gid = grp.getgrnam(group).gr_gid
        if gid in os.getgroups() or gid == os.getgid():
            ok(f"you are in group '{group}'")
        else:
            warn(f"you are not in group '{group}'", f"ask an admin: usermod -aG {group} {user}")
    except KeyError:
        warn(f"group '{group}' does not exist")

    if shared.is_dir() and os.access(shared, os.W_OK | os.X_OK):
        ok("shared cache is writable")
    else:
        warn("shared cache is missing or not writable for you")

    hub_cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if hub_cache and same_path(Path(hub_cache), shared):
        ok("HF_HUB_CACHE points at the shared cache")
    elif hub_cache:
        warn(
            f"HF_HUB_CACHE={hub_cache} overrides the shared cache",
            "remove that export from ~/.bashrc (or similar), then log in again",
        )
    else:
        warn(
            "HF_HUB_CACHE is not set; downloads go to $HF_HOME/hub",
            "log in again to pick up /etc/profile.d/shared-data.sh",
        )
    hf_home = os.environ.get("HF_HOME")
    if hf_home and (same_path(Path(hf_home), shared) or same_path(Path(hf_home), shared.parent)):
        warn(
            f"HF_HOME={hf_home} is shared; it also holds your token and xet cache",
            "point HF_HOME at a personal dir (or unset it); only HF_HUB_CACHE is shared",
        )

    scan = [Path(p) for p in args.scan] if args.scan else default_scan(conf, user, home)
    print("\nhuggingface_hub installs (need >= " + ".".join(map(str, MIN_HUB)) + "):")
    installs = find_hub_installs(scan)
    for env, version in sorted(installs):
        if parse_version(version) < MIN_HUB:
            warn(
                f"{version:<10} {env}",
                f"uv pip install --python {env}/bin/python -U 'huggingface_hub>=1.4'",
            )
        else:
            ok(f"{version:<10} {env}")
    if not installs:
        print("  (none found under " + ", ".join(map(str, scan)) + ")")

    print("\npersonal caches to migrate:")
    caches = find_caches(scan + [home / ".cache" / "huggingface"], 5, exclude=shared)
    for cache in caches:
        repos = repo_dirs(cache)
        size = 0 if args.fast else sum(repo_size(r) for r in repos)
        warn(
            f"{cache}: {len(repos)} repos" + (f", {human(size)}" if size else ""),
            f"hf-shared migrate {cache}",
        )
    if not caches:
        print("  (none)")

    print("\nall good" if not bad else f"\n{bad} item(s) to fix")
    return 1 if bad else 0

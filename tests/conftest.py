from __future__ import annotations

import grp
import hashlib
import os
from pathlib import Path

import pytest

from hf_shared.cache import repo_dir_name

REV = "a" * 40


def make_repo(cache: Path, repo_id: str, files: dict[str, bytes], rev: str = REV) -> Path:
    """Lay out a repo the way huggingface_hub does: blobs/, snapshots/<rev>/ links, refs/main."""
    repo = cache / repo_dir_name(repo_id)
    for name, data in files.items():
        blob = repo / "blobs" / hashlib.sha256(data).hexdigest()
        blob.parent.mkdir(parents=True, exist_ok=True)
        blob.write_bytes(data)
        link = repo / "snapshots" / rev / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(os.path.relpath(blob, link.parent))
    (repo / "refs").mkdir(exist_ok=True)
    (repo / "refs" / "main").write_text(rev)
    return repo


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A config pointing at a fresh shared cache and a fake /home, using our own group."""
    shared = tmp_path / "shared"
    shared.mkdir()
    homes = tmp_path / "home"
    homes.mkdir()
    conf = tmp_path / "shared-data.conf"
    conf.write_text(
        f"SHARED_GROUP={grp.getgrgid(os.getgid()).gr_name}\n"
        f'HF_SHARED_CACHE="{shared}"\n'
        f'SHARED_DIRS="{shared}"\n'
        f'SCAN_ROOTS="{homes}"\n'
    )
    monkeypatch.setenv("SHARED_DATA_CONF", str(conf))
    return type("Site", (), {"shared": shared, "homes": homes, "conf": conf})

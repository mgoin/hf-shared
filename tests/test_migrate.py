import os
from types import SimpleNamespace

import pytest
from conftest import REV, make_repo

from hf_shared.cli import main


def blob_inodes(repo):
    return {p.name: p.stat().st_ino for p in (repo / "blobs").iterdir()}


def test_dry_run_changes_nothing(site, capsys):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/model", {"w.safetensors": b"w" * 100})
    assert main(["migrate", str(src)]) == 0
    assert repo.exists()
    assert list(site.shared.iterdir()) == []
    assert "dry run" in capsys.readouterr().out


def test_apply_hardlinks_into_shared_cache_and_removes_source(site):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/model", {"w.safetensors": b"w" * 100, "config.json": b"{}"})
    inodes = blob_inodes(repo)

    assert main(["migrate", str(src), "--apply"]) == 0

    dst = site.shared / "models--org--model"
    assert blob_inodes(dst) == inodes  # same filesystem: no data copied
    assert (dst / "snapshots" / REV / "w.safetensors").read_bytes() == b"w" * 100
    assert (dst / "refs" / "main").read_text() == REV
    assert not repo.exists()


def test_repo_already_shared_is_freed_without_new_data(site, capsys):
    make_repo(site.homes / "alice" / "hub", "org/model", {"w": b"w" * 100})
    main(["migrate", str(site.homes / "alice" / "hub"), "--apply"])
    capsys.readouterr()

    bob = make_repo(site.homes / "bob" / "hub", "org/model", {"w": b"w" * 100})
    assert main(["migrate", str(site.homes / "bob" / "hub"), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "1 repo: will hardlink 0 B and copy 0 B" in out
    assert "100 B is already in the shared cache and will be freed" in out
    assert not bob.exists()


def test_keep_source_and_repo_filter(site):
    src = site.homes / "alice" / "hub"
    keep = make_repo(src, "org/wanted", {"w": b"1"})
    other = make_repo(src, "org/other", {"w": b"2"})

    assert main(["migrate", str(src), "--apply", "--keep-source", "--repo", "org/wanted"]) == 0

    assert (site.shared / "models--org--wanted").exists()
    assert not (site.shared / "models--org--other").exists()
    assert keep.exists() and other.exists()


def test_accepts_hf_home_directory(site):
    hf_home = site.homes / "alice" / ".cache" / "huggingface"
    make_repo(hf_home / "hub", "org/model", {"w": b"1"})
    assert main(["migrate", str(hf_home), "--apply"]) == 0
    assert (site.shared / "models--org--model").exists()


def test_refuses_source_overlapping_the_shared_cache(site, capsys):
    make_repo(site.shared, "org/model", {"w": b"1"})
    assert main(["migrate", str(site.shared), "--apply"]) == 1
    assert "overlaps the shared cache" in capsys.readouterr().out
    assert (site.shared / "models--org--model").exists()


def test_missing_shared_cache_is_an_error(site, tmp_path):
    with pytest.raises(SystemExit, match="missing or not writable"):
        main(["migrate", str(tmp_path), "--dest", str(tmp_path / "nope")])


def test_migrated_files_are_group_writable(site):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/model", {"w": b"1"})
    for blob in (repo / "blobs").iterdir():
        blob.chmod(0o644)
    main(["migrate", str(src), "--apply"])
    for blob in (site.shared / "models--org--model" / "blobs").iterdir():
        assert blob.stat().st_mode & 0o060 == 0o060
    assert os.path.islink(site.shared / "models--org--model" / "snapshots" / REV / "w")


@pytest.fixture
def other_fs(monkeypatch):
    """Pretend every source is on another filesystem, e.g. an NFS-backed home."""
    monkeypatch.setattr("hf_shared.migrate.same_filesystem", lambda a, b: False)


def test_other_filesystem_only_frees_already_shared_repos_by_default(site, other_fs, capsys):
    make_repo(site.shared, "org/shared", {"w": b"s" * 10})
    src = site.homes / "alice" / "hub"
    dup = make_repo(src, "org/shared", {"w": b"s" * 10})
    new = make_repo(src, "org/big", {"w": b"b" * 100})

    assert main(["migrate", str(src), "--apply"]) == 0

    out = capsys.readouterr().out
    assert "new data must be copied" in out
    assert "left in place (needs --copy)" in out
    assert not dup.exists()  # already shared: freed without copying anything
    assert new.exists()  # new data stays put
    assert not (site.shared / "models--org--big").exists()


def test_copy_flag_copies_from_other_filesystem(site, other_fs):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/big", {"w": b"b" * 100})
    inodes = blob_inodes(repo)

    assert main(["migrate", str(src), "--apply", "--copy"]) == 0

    dst = site.shared / "models--org--big"
    assert blob_inodes(dst).keys() == inodes.keys()
    assert blob_inodes(dst) != inodes  # a real copy, not a hardlink
    assert (dst / "snapshots" / REV / "w").read_bytes() == b"b" * 100
    assert not repo.exists()


def test_refuses_copy_that_would_fill_the_shared_disk(site, other_fs, monkeypatch, capsys):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/big", {"w": b"b" * 1000})
    usage = SimpleNamespace(total=10_000, used=9_000, free=1_000)
    monkeypatch.setattr("hf_shared.migrate.shutil.disk_usage", lambda p: usage)

    assert main(["migrate", str(src), "--apply", "--copy"]) == 1

    assert "not enough space" in capsys.readouterr().out
    assert repo.exists()
    assert list(site.shared.iterdir()) == []


def test_interrupted_copy_leaves_no_partial_file(site, other_fs, monkeypatch):
    src = site.homes / "alice" / "hub"
    repo = make_repo(src, "org/big", {"w": b"b" * 100})

    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr("hf_shared.migrate.shutil.copyfileobj", interrupt)
    with pytest.raises(KeyboardInterrupt):
        main(["migrate", str(src), "--apply", "--copy"])

    assert list(site.shared.rglob("*.incomplete")) == []
    assert repo.exists()

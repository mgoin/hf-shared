import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import make_repo

from hf_shared.cli import main

ROOT = Path(__file__).resolve().parent.parent


def test_report_counts_redundant_copies(site, capsys):
    for user in ("alice", "bob"):
        make_repo(site.homes / user / ".cache" / "huggingface" / "hub", "org/big", {"w": b"w" * 50})
    make_repo(site.homes / "alice" / ".cache" / "huggingface" / "hub", "org/solo", {"w": b"s"})

    assert main(["report"]) == 0

    out = capsys.readouterr().out
    assert "duplicated repos: 1, redundant copies use 50 B" in out
    assert "models--org--big" in out and "models--org--solo" not in out.split("duplicated")[1]


def test_doctor_flags_old_huggingface_hub(site, tmp_path, capsys, monkeypatch):
    venv = tmp_path / "proj" / ".venv" / "lib" / "python3.12" / "site-packages"
    (venv / "huggingface_hub-0.36.2.dist-info").mkdir(parents=True)
    monkeypatch.setenv("HF_HUB_CACHE", str(site.shared))
    assert main(["doctor", "--fast", "--scan", str(tmp_path / "proj")]) == 1
    out = capsys.readouterr().out
    assert "FIX   0.36.2" in out
    assert "ok    HF_HUB_CACHE points at the shared cache" in out


def test_built_zipapp_runs_and_keeps_exit_code(site, tmp_path):
    out = tmp_path / "hf-shared"
    subprocess.run([str(ROOT / "scripts" / "build.sh"), str(out)], check=True)
    env = {**os.environ, "SHARED_DATA_CONF": str(site.conf)}
    version = subprocess.run([str(out), "--version"], capture_output=True, text=True)
    assert version.stdout.startswith("hf-shared ")
    # HF_HUB_CACHE unset -> doctor has something to fix -> non-zero exit.
    env.pop("HF_HUB_CACHE", None)
    doctor = subprocess.run([str(out), "doctor", "--fast"], env=env)
    assert doctor.returncode == 1


@pytest.mark.skipif(not shutil.which("setfacl"), reason="needs the acl package")
def test_fixperms_makes_shared_dirs_group_writable(site):
    d = site.shared / "models--org--x"
    d.mkdir()
    d.chmod(0o700)
    f = d / "file"
    f.write_text("x")
    f.chmod(0o600)
    env = {**os.environ, "SHARED_DATA_CONF": str(site.conf)}

    subprocess.run([str(ROOT / "sbin" / "shared-data-fixperms")], env=env, check=True)

    assert d.stat().st_mode & 0o2070 == 0o2070
    assert f.stat().st_mode & 0o060 == 0o060
    acl = subprocess.run(["getfacl", "-p", str(d)], capture_output=True, text=True).stdout
    assert "default:group::rwx" in acl


def test_report_ignores_empty_stub_duplicates(site, capsys):
    """A repo dir with refs but no files (an aborted download) is not a redundant copy."""
    for user in ("alice", "bob"):
        hub = site.homes / user / ".cache" / "huggingface" / "hub"
        (hub / "models--org--stub" / "refs").mkdir(parents=True)
    make_repo(site.homes / "alice" / ".cache" / "huggingface" / "hub", "org/real", {"w": b"r"})

    main(["report"])

    assert "duplicated repos: 0" in capsys.readouterr().out


DAY = 86400


def age(repo, atime_days, mtime_days=None):
    """Set every blob's last read (and write) time to that many days ago."""
    now = time.time()
    mtime_days = atime_days if mtime_days is None else mtime_days
    for blob in (repo / "blobs").iterdir():
        os.utime(blob, (now - atime_days * DAY, now - mtime_days * DAY))


def test_stale_lists_unused_repos_across_personal_and_shared_caches(site, capsys):
    home = site.homes / "alice" / ".cache" / "huggingface" / "hub"
    age(make_repo(home, "org/old", {"w": b"o" * 70}), 60)
    make_repo(home, "org/fresh", {"w": b"f" * 10})
    age(make_repo(site.shared, "org/old-shared", {"w": b"s" * 30}), 45)

    assert main(["report", "--stale", "30"]) == 0

    out = capsys.readouterr().out.split("in 30+ days")[1]
    assert ": 2, using 100 B" in out
    assert "model/org/old " in out and "model/org/old-shared" in out
    assert "org/fresh" not in out
    assert "<- shared" in out
    assert str(site.shared / "models--org--old-shared") in out.split("delete the ones")[1]


def test_stale_counts_a_recent_read_as_use(site, capsys):
    """An old download that someone loaded yesterday is not stale."""
    home = site.homes / "alice" / ".cache" / "huggingface" / "hub"
    age(make_repo(home, "org/loaded", {"w": b"l"}), atime_days=1, mtime_days=90)

    main(["report", "--stale", "30"])

    assert "in 30+ days: 0" in capsys.readouterr().out


def test_stale_warns_when_reads_are_not_recorded(site, capsys, monkeypatch):
    monkeypatch.setattr("hf_shared.report.mount_of", lambda p: ("/", "ext4", {"rw", "noatime"}))
    main(["report", "--stale", "30"])
    assert "mounted noatime" in capsys.readouterr().out


@pytest.mark.parametrize(
    "dir_name, expected",
    [
        ("models--Qwen--Qwen3-8B", "model/Qwen/Qwen3-8B"),
        ("datasets--openai--gsm8k", "dataset/openai/gsm8k"),
        ("datasets--gsm8k", "dataset/gsm8k"),
    ],
)
def test_repo_id_matches_hf_cache_rm(dir_name, expected):
    from hf_shared.report import repo_id

    assert repo_id(dir_name) == expected

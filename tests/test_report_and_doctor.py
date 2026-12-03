import os
import shutil
import subprocess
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

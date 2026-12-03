import os

import pytest
from conftest import make_repo

from hf_shared.cache import find_caches, human, repo_dir_name, repo_size, search_tops
from hf_shared.config import DEFAULTS, load_conf


def test_defaults_apply_without_a_config_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARED_DATA_CONF", str(tmp_path / "missing.conf"))
    assert load_conf() == DEFAULTS


def test_config_parses_shell_style_lines(tmp_path, monkeypatch):
    conf = tmp_path / "c.conf"
    conf.write_text('# comment\nSHARED_GROUP=users\nSCAN_ROOTS="/data /home"\n\n')
    monkeypatch.setenv("SHARED_DATA_CONF", str(conf))
    c = load_conf()
    assert c["SHARED_GROUP"] == "users"
    assert c["SCAN_ROOTS"] == "/data /home"
    assert c["HF_SHARED_CACHE"] == DEFAULTS["HF_SHARED_CACHE"]


@pytest.mark.parametrize(
    "repo_id, expected",
    [
        ("Qwen/Qwen3-8B", "models--Qwen--Qwen3-8B"),
        ("model/Qwen/Qwen3-8B", "models--Qwen--Qwen3-8B"),
        ("dataset/openai/gsm8k", "datasets--openai--gsm8k"),
        ("models--Qwen--Qwen3-8B", "models--Qwen--Qwen3-8B"),
    ],
)
def test_repo_dir_name(repo_id, expected):
    assert repo_dir_name(repo_id) == expected


def test_human():
    assert human(512) == "512 B"
    assert human(1.5e9) == "1.5 GB"
    assert human(3e15) == "3000.0 TB"


def test_repo_size_counts_shared_blobs_once(tmp_path):
    repo = make_repo(tmp_path, "a/b", {"x.bin": b"1" * 10, "y.bin": b"2" * 5})
    make_repo(tmp_path, "a/b", {"x.bin": b"1" * 10}, rev="b" * 40)
    assert repo_size(repo) == 15


def test_report_search_finds_default_hf_home_under_each_home(tmp_path):
    """Most personal caches live in ~/.cache/huggingface/hub, which the walk itself prunes."""
    hub = tmp_path / "home" / "alice" / ".cache" / "huggingface" / "hub"
    make_repo(hub, "a/b", {"x": b"x"})
    custom = tmp_path / "home" / "bob" / "hf-cache" / "hub"
    make_repo(custom, "a/b", {"x": b"x"})
    caches = find_caches(search_tops([tmp_path / "home"]), 5, exclude=None)
    assert sorted(caches) == sorted([hub, custom])


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read everything")
def test_unreadable_roots_are_skipped(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert find_caches(search_tops([locked / "inner", locked]), 5, exclude=None) == []
    finally:
        locked.chmod(0o755)

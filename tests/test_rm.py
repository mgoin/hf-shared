import os
import shlex
import time

from conftest import REV, make_repo

from hf_shared.cli import main


def test_rm_by_path_removes_repo_and_its_locks(site, capsys):
    hub = site.homes / "alice" / "hub"
    repo = make_repo(hub, "org/model", {"w": b"w" * 40})
    (hub / ".locks" / repo.name).mkdir(parents=True)
    keep = make_repo(hub, "org/other", {"w": b"o"})

    assert main(["rm", str(repo)]) == 0

    assert not repo.exists() and not (hub / ".locks" / repo.name).exists()
    assert keep.exists()
    assert "freed up to 40 B" in capsys.readouterr().out


def test_rm_repo_id_means_the_shared_cache(site):
    repo = make_repo(site.shared, "org/model", {"w": b"w"})
    data = make_repo(site.shared, "dataset/org/data", {"d": b"d"})
    assert main(["rm", "org/model", "dataset/org/data"]) == 0
    assert not repo.exists() and not data.exists()


def test_rm_refuses_anything_but_a_repo_directory(site, capsys):
    hub = site.homes / "alice" / "hub"
    repo = make_repo(hub, "org/model", {"w": b"w"})
    assert main(["rm", str(hub), str(repo / "snapshots"), "org/missing"]) == 1
    assert repo.exists()
    assert capsys.readouterr().out.count("skipping") == 3


def test_rm_cleans_cache_wide_blobs_only_this_repo_used(tmp_path):
    """hub 2.x stores blobs once per cache; keep those another repo still links to."""
    cache = tmp_path / "hub"
    (cache / "blobs").mkdir(parents=True)
    shared_blob, own_blob, stray = (cache / "blobs" / n for n in ("aaa", "bbb", "partial"))
    for b in (shared_blob, own_blob, stray):
        b.write_bytes(b"x")

    def link(repo_dir, name, blob):
        f = cache / repo_dir / "snapshots" / REV / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.symlink_to(os.path.relpath(blob, f.parent))

    link("models--org--a", "common", shared_blob)
    link("models--org--a", "mine", own_blob)
    link("models--org--b", "common", shared_blob)

    assert main(["rm", str(cache / "models--org--a")]) == 0

    assert shared_blob.exists()  # models--org--b still uses it
    assert not own_blob.exists()
    assert stray.exists()  # not ours: e.g. a download in progress


def test_stale_report_prints_a_runnable_rm_command(site, capsys):
    hub = site.homes / "alice" / ".cache" / "huggingface" / "hub"
    old = [make_repo(hub, f"org/old{i}", {"w": bytes([i]) * 5}) for i in range(2)]
    fresh = make_repo(hub, "org/fresh", {"w": b"f"})
    then = time.time() - 60 * 86400
    for repo in old:
        for blob in (repo / "blobs").iterdir():
            os.utime(blob, (then, then))

    main(["report", "--stale", "30"])
    out = capsys.readouterr().out
    command = out.split("delete the ones listed above with:\n")[1].replace("\\\n", " ")
    argv = shlex.split(command)
    assert argv[:2] == ["hf-shared", "rm"]

    assert main(argv[1:]) == 0
    assert not any(r.exists() for r in old)
    assert fresh.exists()

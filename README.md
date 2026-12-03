# hf-shared

One Hugging Face model cache per machine, shared by every user. Each model is downloaded
once, nobody hits permission errors, and anyone in the group can clean up when the disk fills.

On shared GPU boxes every user keeps a private `~/.cache/huggingface`, so the same 400 GB
checkpoint ends up on disk two or three times. Since `huggingface_hub` 1.4 the hub cache is
safe to share between users; what remains is keeping permissions right. `hf-shared` does that,
and moves existing personal caches into the shared one without copying data.

## Install (admin, once per machine)

```bash
git clone https://github.com/mgoin/hf-shared && cd hf-shared
sudo vi etc/shared-data.conf      # optional: group, cache path, scan roots
sudo ./install.sh                 # idempotent; re-run to upgrade
for u in $(ls /home); do id "$u" >/dev/null 2>&1 && sudo usermod -aG hf "$u"; done
sudo hf-shared report             # what is duplicated today
```

Or download `hf-shared-<version>.tar.gz` from the releases page and run `sudo ./install.sh`
from it. Remove everything except the cached data with `sudo ./uninstall.sh`.

## Use (every user)

Log in again, then:

```bash
hf-shared doctor                              # group, env vars, old huggingface_hub venvs
hf-shared migrate ~/.cache/huggingface        # dry run
hf-shared migrate ~/.cache/huggingface --apply
```

See [docs/users.md](docs/users.md) for the full user guide.

## Commands

| Command | What it does |
|---|---|
| `hf-shared doctor` | Checks group membership, `HF_HUB_CACHE`/`HF_HOME`, finds venvs with `huggingface_hub` < 1.4 and personal caches still to migrate. Exits 1 if anything needs fixing. |
| `hf-shared migrate SRC... [--apply] [--copy] [--keep-source] [--repo ID]` | Moves personal caches (hub dir or `HF_HOME`) into the shared cache. Plans everything first and changes nothing on a dry run. On the shared cache's filesystem it hardlinks, so it costs no space or time. From another filesystem (an NFS-backed home, say) it only frees repos the shared cache already has, unless `--copy` is given; it refuses a copy that would leave less than 5% of the shared disk free. Every file is checked before the source is deleted, and an interrupted copy leaves no partial files. |
| `hf-shared report [--root DIR...] [--top N]` | Lists the shared cache and every cache under `SCAN_ROOTS`, repos stored more than once with the space they waste, and the largest repos in the shared cache. Run as root to see everyone's caches. |
| `hf-shared report --stale DAYS` | Instead lists repos nobody has read or written in `DAYS` days, largest first, with who downloaded each, totals per owner and one `hf-shared rm` command to delete them. Loading a model counts as a read. Needs access times (`relatime`, the Linux default); warns on `noatime` mounts. |
| `hf-shared rm REPO...` | Deletes repos, given as a repo directory (as `report` prints it) or as `org/name` / `dataset/org/name` in the shared cache. Same result as `hf cache rm`, but needs only the system `python3`, so it works under `sudo`. Also removes the repo's locks and, in hub 2.x caches, blobs no other repo uses. |

## Configuration

`/etc/shared-data.conf` (shell syntax; `SHARED_DATA_CONF` overrides the path):

| Key | Default | Meaning |
|---|---|---|
| `SHARED_GROUP` | `hf` | Members can read, write and delete everything under `SHARED_DIRS`. Created by `install.sh` if missing. |
| `HF_SHARED_CACHE` | `/srv/hf/hub` | The shared hub cache. Exported as `HF_HUB_CACHE` for every user. Put it on the same filesystem as the personal caches so `migrate` can hardlink. |
| `SHARED_DIRS` | `/srv/hf/hub` | Directories that get group-shared permissions and the hourly repair. Add other team directories (datasets, checkpoints) here. |
| `SCAN_ROOTS` | `/home /root` | Where `report` looks for caches, and `<root>/$USER` is where `doctor` looks for venvs. |

## How it works

`install.sh` sets up:

| Item | Purpose |
|---|---|
| `/etc/profile.d/shared-data.sh`, `/etc/environment` | `HF_HUB_CACHE=$HF_SHARED_CACHE` for login shells and every other ssh session (VS Code remote, non-interactive ssh). Only the hub cache is shared; `HF_HOME` (token, xet cache) stays per user. |
| `SHARED_DIRS` owned `root:$SHARED_GROUP`, mode 2775, default ACL `g::rwx` | New files are group-writable whatever the creator's umask, and new directories keep the group. |
| `shared-data-fixperms` + hourly systemd timer | Runs as root at idle priority and repairs anything that bypassed the ACL: files moved in with `mv`/`rsync -a`/`cp -p`, or lock files from old `huggingface_hub`. Leaves the read-only blob store of hub 2.x alone. |
| `/usr/local/bin/hf-shared` | A single-file zipapp run by the system `python3` with `-I`; no dependencies. |

Known failure modes, and what covers them:

| Cause | Effect | Covered by |
|---|---|---|
| `huggingface_hub` < 1.4 creates lock files as 0644 | the next user's download fails with `PermissionError` | `doctor` finds old venvs; the timer fixes stray locks |
| files moved in with `mv`, `rsync -a` or `cp -p` | keep the old owner and mode, miss the ACL | use `migrate`; the timer fixes the rest |
| hub writes `trees/<commit>.json` as 0600 (upstream bug) | a harmless warning for other users | the timer |

## Upgrading

Pull (or download the new release) and re-run `sudo ./install.sh`. It never overwrites an
existing `/etc/shared-data.conf`; new keys fall back to their defaults. See
[CHANGELOG.md](CHANGELOG.md).

## Development

Runtime is stdlib only and must keep working on Python 3.9.

```bash
make test     # pytest, no root needed
make lint     # ruff + shellcheck
make build    # dist/hf-shared
bin/hf-shared doctor    # run from the checkout
```

Releases: bump `__version__` in `src/hf_shared/__init__.py`, add a CHANGELOG entry, and push a
matching `vX.Y.Z` tag. CI builds the zipapp and the install tarball.

## Roadmap

- Detect models stored as plain folders (`hf download --local-dir`, copied checkpoints) that
  duplicate a cached repo, and offer to replace them with a link to the shared snapshot.
- `report --json` for dashboards and alerts.

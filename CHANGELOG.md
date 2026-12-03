# Changelog

## Unreleased

- `migrate` plans every repo before changing anything, then applies.
- From another filesystem, `migrate` no longer copies by default: it frees the repos the shared
  cache already has and leaves the rest in place. `--copy` copies them. Previously it silently
  copied everything, which can move terabytes from a roomy network mount onto a full local disk.
- `migrate` refuses a copy that would leave less than 5% of the shared disk free, before
  touching anything.
- An interrupted copy (Ctrl-C) no longer leaves `*.migrate.incomplete` files behind.
- `migrate` names the source's filesystem and mount point, and where a symlinked cache really
  lives, instead of just "other filesystem".
- `report` shows who downloaded a shared repo from its files' owner, not the repo
  directory, which reads "root" after an admin migration.
- `report` no longer lists empty stub repos (refs, no files) as duplicates.
- New `report --stale DAYS`: repos nobody has read or written in DAYS days across the shared
  and personal caches, largest first, with owners, per-owner totals and delete commands. Warns
  when a cache's filesystem is mounted `noatime`.
- New `hf-shared rm REPO...`: deletes repos by path or by `org/name` in the shared cache,
  without the `hf` CLI, so it works under `sudo`. Cleans up locks and, for hub 2.x caches,
  blobs only that repo used. `report` now prints `hf-shared rm` commands, and `--stale`
  prints one command covering every repo it lists.
- `report` always includes the shared cache, so a personal copy of a repo that is already
  shared shows up as a duplicate.

## 0.1.0

First release as a standalone project, from the `shared-data-setup` bundle used on the first
two machines.

- `hf-shared` is now a package (`src/hf_shared`) shipped as a single-file zipapp; still stdlib
  only, Python 3.9+.
- `report` finds caches in every `~/.cache/huggingface`, where most personal caches live; the
  old version skipped them. It also no longer crashes on unreadable directories when run
  without root.
- `report` and `doctor` take their search roots from the new `SCAN_ROOTS` key instead of a
  hardcoded `/data`.
- `install.sh` creates `SHARED_GROUP` if missing, installs `acl` with apt or dnf, and also
  sets `HF_HUB_CACHE` in `/etc/environment` so non-login sessions get it.
- New `uninstall.sh`.
- Defaults changed to group `hf` and cache `/srv/hf/hub`. Existing installs keep their
  `/etc/shared-data.conf`.

Upgrading a machine installed from the old bundle: if its caches live outside `/home` and
`/root` (for example under `/data`), add them to `SCAN_ROOTS`, e.g.
`SCAN_ROOTS="/data /home /root"`, then re-run `sudo ./install.sh`.

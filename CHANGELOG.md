# Changelog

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

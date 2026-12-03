#!/bin/bash
# Install or upgrade hf-shared. Idempotent; run as root from a checkout or release tarball.
#   sudo ./install.sh
# DESTDIR=/some/dir ./install.sh stages the files only (no root, no systemd, no users).
set -euo pipefail
cd "$(dirname "$0")"

D=${DESTDIR:-}
if [ -z "$D" ] && [ "$(id -u)" -ne 0 ]; then
    echo "run as root (or set DESTDIR to stage files)" >&2
    exit 1
fi

# Keep an existing config so upgrades never clobber local edits.
if [ ! -e "$D/etc/shared-data.conf" ]; then
    install -D -m 0644 etc/shared-data.conf "$D/etc/shared-data.conf"
fi
# shellcheck source=etc/shared-data.conf
source "$D/etc/shared-data.conf"

# Release tarballs ship a prebuilt dist/hf-shared. A checkout always rebuilds (into a temp
# dir, so root leaves nothing behind) so that `git pull && sudo ./install.sh` upgrades.
bin=dist/hf-shared
if [ -d src/hf_shared ]; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    bin=$tmp/hf-shared
    scripts/build.sh "$bin"
fi
install -D -m 0755 "$bin" "$D/usr/local/bin/hf-shared"
install -D -m 0755 sbin/shared-data-fixperms "$D/usr/local/sbin/shared-data-fixperms"
install -D -m 0644 systemd/shared-data-fixperms.service \
    "$D/etc/systemd/system/shared-data-fixperms.service"
install -D -m 0644 systemd/shared-data-fixperms.timer \
    "$D/etc/systemd/system/shared-data-fixperms.timer"

mkdir -p "$D/etc/profile.d"
cat > "$D/etc/profile.d/shared-data.sh" <<EOF
# Installed by hf-shared: share Hugging Face downloads between users.
# Only the hub cache is shared; HF_HOME (token, xet cache) stays per user.
# To opt out, set HF_HUB_CACHE in ~/.bashrc.
export HF_HUB_CACHE=$HF_SHARED_CACHE
EOF

if [ -n "$D" ]; then
    echo "staged into $D"
    exit 0
fi

if ! command -v setfacl >/dev/null; then
    if command -v apt-get >/dev/null; then apt-get install -y acl; else dnf -y install acl; fi
fi
getent group "$SHARED_GROUP" >/dev/null || groupadd "$SHARED_GROUP"

# profile.d only reaches login shells; /etc/environment (pam_env) also covers
# non-interactive ssh, VS Code remote servers and tmux started before install.
sed -i '/^HF_HUB_CACHE=/d' /etc/environment
echo "HF_HUB_CACHE=$HF_SHARED_CACHE" >> /etc/environment

for d in $SHARED_DIRS; do
    mkdir -p "$d"
    chown root:"$SHARED_GROUP" "$d"
    chmod 2775 "$d"
    setfacl -d -m u::rwx,g::rwx,o::rx "$d"
done

systemctl daemon-reload
systemctl enable --now shared-data-fixperms.timer
echo "running the first permission repair (may take a few minutes)..."
/usr/local/sbin/shared-data-fixperms

echo "installed $(/usr/local/bin/hf-shared --version)."
echo "Add people to the group, e.g. every account with a home dir:"
echo "  for u in \$(ls /home); do id \"\$u\" >/dev/null 2>&1 && usermod -aG $SHARED_GROUP \"\$u\"; done"
echo "Users: log in again, then run 'hf-shared doctor'."

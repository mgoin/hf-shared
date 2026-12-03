#!/bin/bash
# Remove hf-shared's scripts, timer and environment settings. Never touches cached
# data, the config file or the group; users fall back to their own caches.
#   sudo ./uninstall.sh [--purge-config]
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root" >&2
    exit 1
fi

systemctl disable --now shared-data-fixperms.timer 2>/dev/null || true
rm -f /etc/profile.d/shared-data.sh \
    /etc/systemd/system/shared-data-fixperms.service \
    /etc/systemd/system/shared-data-fixperms.timer \
    /usr/local/sbin/shared-data-fixperms \
    /usr/local/bin/hf-shared
systemctl daemon-reload
sed -i '/^HF_HUB_CACHE=/d' /etc/environment

if [ "${1:-}" = "--purge-config" ]; then
    rm -f /etc/shared-data.conf
fi
echo "uninstalled; the shared cache and its contents are untouched."

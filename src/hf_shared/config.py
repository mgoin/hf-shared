"""Site configuration: shell-style KEY=value lines in /etc/shared-data.conf."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_CONF = "/etc/shared-data.conf"
DEFAULTS = {
    "SHARED_GROUP": "hf",
    "HF_SHARED_CACHE": "/srv/hf/hub",
    "SCAN_ROOTS": "/home /root",
}


def conf_path() -> Path:
    return Path(os.environ.get("SHARED_DATA_CONF", DEFAULT_CONF))


def load_conf() -> dict[str, str]:
    # Defaults apply before an admin installs the config file.
    conf = dict(DEFAULTS)
    try:
        with open(conf_path()) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    conf[key.strip()] = value.strip().strip("\"'")
    except FileNotFoundError:
        pass
    return conf

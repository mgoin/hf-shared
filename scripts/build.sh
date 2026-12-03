#!/bin/bash
# Build dist/hf-shared: a single-file zipapp that needs only the system python3.
#   scripts/build.sh [OUTPUT]
set -euo pipefail
cd "$(dirname "$0")/.."

out=${1:-dist/hf-shared}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

cp -r src/hf_shared "$stage/"
find "$stage" -name __pycache__ -prune -exec rm -rf {} +
# zipapp's own -m entry point drops main()'s return code; exit with it instead.
cat > "$stage/__main__.py" <<'EOF'
import sys

from hf_shared.cli import main

sys.exit(main())
EOF

mkdir -p "$(dirname "$out")"
# -I: root runs this, so ignore PYTHON* env vars and the user site directory.
python3 -m zipapp "$stage" -p "/usr/bin/python3 -I" -o "$out"
chmod 0755 "$out"
echo "built $out ($("$out" --version))"

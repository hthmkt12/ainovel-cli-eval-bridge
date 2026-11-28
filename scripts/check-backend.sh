#!/usr/bin/env bash
# Cheap backend health probe: hits the configured health_path with the
# configured token, prints OK/FAIL, and never starts an eval or the bridge.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BRIDGE="$SCRIPT_DIR/agy_eval_bridge.py"

if [[ ! -f "$BRIDGE" ]]; then
  echo "FAIL: bridge script missing: $BRIDGE"
  exit 1
fi

exec python3 "$BRIDGE" --check "$@"

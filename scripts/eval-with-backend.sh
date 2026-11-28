#!/usr/bin/env bash
# Run `ainovel-cli eval` against the configured eval backend.
#
# Starts the local OpenAI-compatible bridge only when it is not responding,
# writes a throwaway ainovel-cli config OUTSIDE the repo, then execs the eval.
# AINOVEL_BACKEND_ID selects the backend from evals/backends.json. No credential
# value is ever written to the config, logs, or stdout.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
BACKENDS="$REPO_ROOT/evals/backends.json"
BRIDGE="$SCRIPT_DIR/agy_eval_bridge.py"

if [[ ! -f "$BACKENDS" || ! -f "$BRIDGE" ]]; then
  echo "eval: missing backends.json or bridge script" >&2
  exit 1
fi

read_config_value() {
  python3 - "$BACKENDS" "$1" <<'PY'
import json
import sys

path, key = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as handle:
    cfg = json.load(handle)
harness = cfg["harness"]
print(harness["bridge_url"] if key == "bridge_url" else harness["model"])
PY
}

read_default_id() {
  python3 - "$BACKENDS" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    cfg = json.load(handle)
print(cfg.get("default") or cfg["backends"][0]["id"])
PY
}

BRIDGE_URL="$(read_config_value bridge_url)"
MODEL="$(read_config_value model)"
DESIRED_ID="${AINOVEL_BACKEND_ID:-$(read_default_id)}"

STATE_DIR="${TMPDIR:-/tmp}/ainovel-eval-backend"
PID_FILE="$STATE_DIR/bridge.pid"
ID_FILE="$STATE_DIR/backend.id"
LOG_FILE="$STATE_DIR/bridge.log"
mkdir -p "$STATE_DIR"

bridge_alive() {
  python3 - "$BRIDGE_URL" <<'PY'
import sys
import urllib.request

try:
    with urllib.request.urlopen(sys.argv[1].rstrip("/") + "/models", timeout=1) as response:
        raise SystemExit(0 if response.status < 400 else 1)
except Exception:
    raise SystemExit(1)
PY
}

restart_owned_bridge() {
  if [[ -f "$PID_FILE" ]]; then
    old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ "$old_pid" =~ ^[0-9]+$ ]]; then
      kill "$old_pid" 2>/dev/null || true
      for _ in $(seq 1 30); do
        kill -0 "$old_pid" 2>/dev/null || break
        sleep 0.1
      done
    fi
  fi
  nohup python3 "$BRIDGE" >>"$LOG_FILE" 2>&1 &
  echo "$!" > "$PID_FILE"
  printf '%s' "$DESIRED_ID" > "$ID_FILE"
}

if bridge_alive; then
  running_id="$(cat "$ID_FILE" 2>/dev/null || true)"
  if [[ "$running_id" != "$DESIRED_ID" && -f "$PID_FILE" ]]; then
    restart_owned_bridge
  fi
else
  restart_owned_bridge
fi

for _ in $(seq 1 50); do
  bridge_alive && break
  sleep 0.1
done
if ! bridge_alive; then
  echo "eval: bridge did not become ready; see $LOG_FILE" >&2
  exit 1
fi

# Throwaway config lives outside the repo: provider=bridge, api_key=local,
# base_url from harness.bridge_url, json_schema=false, no reasoning_effort.
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ainovel-eval-config.XXXXXX")"
TMP_CONFIG="$TMP_DIR/config.json"
python3 - "$BACKENDS" "$TMP_CONFIG" <<'PY'
import json
import sys

source, target = sys.argv[1], sys.argv[2]
with open(source, encoding="utf-8") as handle:
    harness = json.load(handle)["harness"]
provider = harness.get("provider", "bridge")
model = harness["model"]
config = {
    "provider": provider,
    "model": model,
    "providers": {
        provider: {
            "type": "openai",
            "api_key": "local",
            "base_url": harness["bridge_url"],
            "models": [
                {"name": model, "json_schema": False, "context_window": 200000}
            ],
        }
    },
}
with open(target, "w", encoding="utf-8") as handle:
    json.dump(config, handle, indent=2)
PY

cd "$REPO_ROOT"
exec go run ./cmd/ainovel-cli eval "$@" --config "$TMP_CONFIG"

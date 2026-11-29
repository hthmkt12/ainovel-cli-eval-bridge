# Eval backends

`evals/backends.json` selects which model backend an `ainovel-cli eval` run uses. A
small local bridge (`scripts/agy_eval_bridge.py`) exposes an OpenAI-compatible
endpoint so eval harness code needs no changes: it keeps talking to
`/v1/chat/completions`, while the bridge translates each request to the backend's
native format.

## Files

| File | Role |
|---|---|
| `evals/backends.json` | version, default backend id, backend list, harness settings |
| `scripts/agy_eval_bridge.py` | stateless OpenAI-compatible server on `127.0.0.1:18082` |
| `scripts/check-backend.sh` | cheap health probe; never runs an eval |
| `scripts/eval-with-backend.sh` | starts bridge if needed, builds temp config, runs eval |

## Backend configuration

```json
{
  "version": 1,
  "default": "agy-direct-low",
  "backends": [
    {
      "id": "agy-direct-low",
      "kind": "antigravity-direct",
      "base_url": "https://daily-cloudcode-pa.googleapis.com/v1internal",
      "model": "gemini-3.8-flash-low",
      "project": "aicode-consumers",
      "auth_env": "AINOVEL_BACKEND_API_KEY",
      "timeout": 900,
      "health_path": "/v1internal:loadCodeAssist"
    }
  ],
  "harness": {
    "provider": "bridge",
    "model": "gemini-3.8-flash-low",
    "bridge_url": "http://127.0.0.1:18082/v1"
  }
}
```

- `kind=antigravity-direct`: requests go to
  `<base_url>:streamGenerateContent?alt=sse`. The bridge sends the native
  Antigravity CLI `User-Agent` (required for consumer-account eligibility),
  omits `project` and `X-Goog-User-Project`, and merges SSE `data:` chunks into
  one normalized response (text, tool calls, `thoughtSignature` replay, usage,
  finish reason; `[DONE]` ends the stream early). Health probing still uses the
  origin of `base_url` plus `health_path`. The `project` config field is kept
  for compatibility but is not transmitted on this transport.
- `kind=openai-compatible`: requests are forwarded as plain OpenAI chat
  completions to `<base_url>/chat/completions`.
- `timeout` is in seconds. `health_path` is an absolute path.
- `AINOVEL_BACKEND_ID` overrides `default`. The bridge binds the backend at
  startup; stop/restart it (or set a different id before it starts) to switch.

## Usage

```bash
# Health check first (no eval, no quota spent on generation)
scripts/check-backend.sh

# Run eval with the default backend
scripts/eval-with-backend.sh --cases evals/cases/smoke --ci

# Run eval with an explicit backend
AINOVEL_BACKEND_ID=agy-direct-low \
  scripts/eval-with-backend.sh --cases evals/cases/smoke --ci
```

`eval-with-backend.sh` starts the bridge only if `127.0.0.1:18082` is not
responding, writes a throwaway ainovel-cli config under `mktemp -d` **outside
the repo** (`provider=bridge`, `api_key=local`, `base_url` from
`harness.bridge_url`, `json_schema=false`, and no `reasoning_effort`), then
`exec`s `go run ./cmd/ainovel-cli eval "$@" --config <temp-config>`. The bridge
and temp config are intentionally left in place after the run for reuse; remove
`$TMPDIR/ainovel-eval-backend` to stop the bridge.

## Credential injection

- The bridge reads the token from the environment variable named by
  `auth_env` (default: `AINOVEL_BACKEND_API_KEY`). Export it in the shell before
  starting the bridge:
  ```bash
  export AINOVEL_BACKEND_API_KEY='...'
  ```
- For `antigravity-direct`, if that variable is empty, the bridge exchanges the
  local Orca ACP refresh token at
  `~/.config/orca/antigravity-chat/antigravity-acp/acp_token.json` and caches the
  access token in memory only. A `401` from upstream triggers one refresh and
  one retry. The bridge does **not** read the desktop Secret Service keyring;
  inject the token into the process environment at run time, e.g.
  `export AINOVEL_BACKEND_API_KEY='...'` before `check-backend.sh` or
  `eval-with-backend.sh`. No token is written to the generated config, a
  checkpoint, or any log.
- Upstream `4xx` errors are returned to the eval client as the same non-retryable
  `4xx` status (not `502`), so litellm cannot loop forever on a permission or
  license failure. Only `5xx` is mapped to retryable `502`.
- Tokens are never printed, logged, or written into any file. The health probe
  and bridge use the same resolution path.

## Two-consecutive-clean-runs requirement

A backend change is only accepted as clean after **two consecutive eval runs**
with the same backend id, same case set, and no code/prompt changes between
them. Both runs must reach `PASS`/`WARN` with no hard fail and no new
critical finding. If either run fails, the backend is not considered validated;
investigate before rerunning. `--repeat N` inside a single command is not a
substitute for two separate invocations.

## No secrets in repo

- Never commit API keys, refresh tokens, access tokens, or filled-in config
  files. `evals/backends.json` stores only the **name** of the auth env var.
- The generated eval config contains the literal dummy `api_key=local`; the
  real credential stays in the environment or in the user's ACP token cache.
- Bridge logs and error messages carry status codes and error classes only,
  never credential values. If a secret is accidentally exposed, rotate it and
  scrub history before proceeding.

# Bounded stall probe — 2026-11-28 (local)

Target: `/home/hth/Màn hình nền/ainovel-cli-kentjuno-wt-eval-backends`. HEAD `9b5c138c63077830491be8dbae98966bedb93c0a` (unchanged). No commits, no checkout, no edits to `evals/backends.json`, `scripts/*`, `docs/*`, or Go files. Writes limited to this report dir. All commands foreground with explicit bounds; no detached waits. Timestamps: UTC `Z` from captures, local `+0700`.

## Verdict

| Hypothesis | Verdict | Basis |
|---|---|---|
| H1 — bridge hangs before sending upstream `generateContent` | **Rejected** | Minimal bridge request answered in **0.535 s** with `502 {"error":{"message":"upstream HTTP 403",...}}`. Bridge reached upstream. |
| H2 — bridge waits forever on upstream response | **Rejected for the probed path** | Direct upstream `:generateContent` returned HTTP **403 in 0.209 s** (1711-byte body). Bridge's 900 s timeout was never approached. |
| H3 — engine never sends a request to the bridge | **Not supported as stated** | Engine→bridge TCP connection established at 13:22:17Z, same second as engine boot, held until the 300 s cap. Go HTTP clients dial on demand; an idle connection alone is not proof of a request, but it is inconsistent with "never sends". |
| **Fourth mechanism (best supported)** | **Supported** | Upstream 403 (missing `serviceusage.services.use` on project `aicode-consumers`) → bridge 502 → litellm classifies 502 as retryable → `llmretry.Generate` retries forever with exponential backoff (cap 60 s), progress only via callback → headless log frozen at 6 lines, no result, no Gate. |

**Conclusive on H1/H2.** On the exact HTTP request from the engine, evidence is **indirect**: `BridgeHandler.log_message()` is a no-op (`scripts/agy_eval_bridge.py:616-618`), so no request line was ever written; the "engine issued a request and is stuck in a silent 502 retry loop" reading is inferred from the connection timing plus the retry code, not from a captured request.

## Commands and evidence (redacted; no credential material printed)

### 1. Port check + controlled bridge

```sh
ss -ltnp | grep 18082                      # before: "ss: no 18082"
lsof -iTCP:18082 -sTCP:LISTEN -nP          # before: "lsof: no 18082"
setsid nohup python3 scripts/agy_eval_bridge.py \
  >>plans/reports/live-eval-20261128/bridge-probe.log 2>&1 </dev/null &
timeout 15s python3 scripts/agy_eval_bridge.py --check   # -> OK, exit 0
```

Started listener: `127.0.0.1:18082`, **python3 PID 67730**. The first `$!` captured wrapper PID 67728; PID corrected to the real listener using `ss -ltnp` and recorded in `bridge.pid`. Bridge log had exactly one line:

```
bridge listening on 127.0.0.1:18082 (backend=agy-direct-low, model=gemini-3.8-flash-low)
```

### 2. OpenAI-compatible POST through bridge (`curl --max-time 30`)

```sh
curl -sS --max-time 30 \
  -o plans/reports/live-eval-20261128/openai-probe-body.txt \
  -w '%{http_code}|%{time_total}|%{size_download}' \
  -H 'Content-Type: application/json' -X POST \
  'http://127.0.0.1:18082/v1/chat/completions' \
  -d '{"model":"gemini-3.8-flash-low","messages":[{"role":"user","content":"Say hi"}],"stream":false,"max_tokens":16}'
```

`curl_exit=0`; `status|elapsed_s|downloaded_bytes = 502|0.534554|67`; `body_bytes=67`; stderr empty. First 300 chars:

```
{"error": {"message": "upstream HTTP 403", "type": "bridge_error"}}
```

=> H1 rejected: request went upstream and came back fast. Bridge log unchanged (one line).

### 3. Direct Antigravity `generateContent` via bridge's own token loader (20 s)

Script `plans/reports/live-eval-20261128/upstream_probe.py`: imports `scripts/agy_eval_bridge.py` with `importlib`, calls `load_config()`, `build_upstream_request()`, `get_token()` (value never printed, never logged), POSTs to `base_url + ":generateContent"` with `urllib` `timeout=20`, redacts excerpts.

```sh
timeout 50s python3 plans/reports/live-eval-20261128/upstream_probe.py \
  > plans/reports/live-eval-20261128/upstream-probe.out
```

```
token_loader=OK (value never printed)
status=403 elapsed_s=0.209 body_bytes=1711
first300={   "error": {     "code": 403,     "message": "Caller does not have required permission to use project aicode-consumers. Grant the caller the roles/serviceusage.serviceUsageConsumer role, or a custom role with the serviceusage.services.use permission, by visiting https://console.developers.google.c [REDACTED]
```

=> H2 rejected: upstream answers in 0.2 s, with a concrete permission failure.

### 4. Bounded eval attempt with live socket capture (300 s cap)

```sh
# driver: plans/reports/live-eval-20261128/eval_probe_driver.sh
setsid timeout --signal=TERM 300s \
  ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 2m --ci \
  > plans/reports/live-eval-20261128/run-probe.log 2>&1 &
# every 0.5 s for 30 s, then every 3 s: ss -tnp | grep 18082 + bridge log tail
```

149 snapshots. First at `13:22:16Z`: `none`. From `13:22:17Z` through final `13:27:16Z`, same 4-tuple, zero queues:

```
ESTAB 0 0 127.0.0.1:52138 127.0.0.1:18082 users:(("ainovel-cli",pid=68773,fd=7))
ESTAB 0 0 127.0.0.1:18082 127.0.0.1:52138 users:(("python3",pid=67730,fd=4))
```

Bridge log tail in every snapshot: only the startup line. `eval_exit=124` (`timeout` TERM at cap). `run-probe.log` = 3 lines (`eval run 20261128-202217 · 3 cases ...`, blank, `▶ architect_long (smoke)`), no `Gate:`. Engine `headless.log` = 6 lines, last at `20:22:17.187+07:00`:

```
... level=DEBUG msg=规则归一化协议选择 ... provider=openai model=gemini-3.8-flash-low schema_fingerprint=154227f415fa
```

Post-eval bridge state: `NLWP=1`, `TIME 00:00:00`, only the LISTEN socket — **no handler thread left waiting on upstream**. After TERM/KILL: `18082 free`, no eval/bridge processes.

### Code evidence for the retry interpretation (read-only)

- `internal/llmcontract/execute.go:93-95` — `Hooks.Resolved` (the last headless line) fires **before** `llmretry.Generate` at line 108; so the 6-line cutoff marks "about to call", not "call completed".
- `internal/llmretry/retry.go:38-73` — retryable errors retry indefinitely with backoff `1,2,4,...,60 s`; retries surface only via `agentcore.ReportToolProgress`, which produced no headless line in this run.
- `go.mod` `github.com/voocel/litellm v1.8.10`; `errors.go:322` maps status `>=500` to `ErrorTypeProvider`; `errors.go:329-332` makes provider errors retryable. Bridge 502 → infinite retry.

## Cleanup / integrity

Bridge PID 67730 stopped; port free; no eval processes. Hashes match `report.md` exactly (`backends.json` 690d1592..., `agy_eval_bridge.py` 9947823f..., `eval-with-backend.sh` 462e85dc..., `check-backend.sh` 165ac744...). HEAD unchanged. New local artifacts only under `plans/reports/live-eval-20261128/`: `probe.md`, `upstream_probe.py`, `eval_probe_driver.sh`, `bridge.pid`, `bridge-probe.log`, `openai-probe-body.txt`, `openai-probe-curl.err`, `upstream-probe.out`, `upstream-probe.err`, `run-probe.log`, `connections-probe.log`, `eval-probe.pid`.

## Unresolved questions

- Confirm the engine's actual HTTP request/retry events: needs request logging in the bridge or progress logging in headless eval — both are code changes, intentionally out of scope here.
- Why health `:loadCodeAssist` passes while `:generateContent` returns 403 — project/scope difference; needs credential/project permission fix (out of scope).
- Whether eval `--timeout 2m` is consulted at all given the unbounded retry loop until context end.

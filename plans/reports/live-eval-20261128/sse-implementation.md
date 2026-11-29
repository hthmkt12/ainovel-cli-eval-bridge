# Antigravity native SSE bridge — implementation report

Date: 2026-11-28
Target: `/home/hth/Màn hình nền/ainovel-cli-kentjuno-wt-eval-backends`
Branch: `orchestrate/eval-backends-20261125`, HEAD `9b5c138c63077830491be8dbae98966bedb93c0a` (unchanged; no commit/push/PR)

## Verdict

Bridge now speaks the native SSE transport and no longer maps upstream 4xx to
retryable 502. `check-backend.sh` prints `OK`. Eval run 1 reached PASS on two of
three smoke cases but hit the prescribed `timeout 900s` cap during the third
case; no `Gate:` line was emitted. **Two consecutive clean runs do not exist**;
run 2 was not started because run 1 did not meet the Gate precondition. Per
instruction, no retry loop was attempted.

## Exact upstream shape

### Bridge request (implemented)

- URL: `<base_url>:streamGenerateContent?alt=sse` →
  `https://daily-cloudcode-pa.googleapis.com/v1internal:streamGenerateContent?alt=sse`
- Method: `POST`
- Headers: `Content-Type: application/json`, `Accept: text/event-stream`,
  `Authorization: Bearer <runtime token>`, and
  `User-Agent: antigravity/cli/1.5.19 (aidev_client; os_type=linux; arch=amd64; cl=1031513713; auth_method=consumer)`.
  No `project` and no `X-Goog-User-Project`.
- Body: `{"model": ..., "requestId": <uuid4 hex>,
  "request": {"contents": ..., "systemInstruction": ...,
  "tools": {"functionDeclarations": [...]}, "toolConfig": ...,
  "generationConfig": ..., "sessionId": ...}}` (i.e.
  `build_upstream_request()` minus `project`).
- 401 triggers one `get_token(force_refresh=True)` and one retry.

### Native `agy` request (captured read-only)

Captured via a temporary local TLS MITM proxy with a process-scoped CA; only
header names and non-credential values were recorded. Token hash (SHA-256 of
`Bearer <token>`) matched the Secret Service item, so the same credential was
used throughout.

- Path/headers: identical to above; native headers were `accept-encoding`,
  `authorization`, `content-length`, `content-type`, `host`, `user-agent`.
- Body top level: `project` (`aicode-consumers`), `requestId`
  (`agent/<uuid>/<epoch_ms>/<uuid>/<n>`), `request`, `model`
  (`gemini-3.8-flash-low`), `userAgent` (`antigravity`), `requestType` (`agent`).
- `request` keys: `contents`, `systemInstruction`, `tools` (a **list** of
  `{"functionDeclarations": [...]}`), `labels` (cascade/trajectory metadata),
  `generationConfig` (`maxOutputTokens: 65536`,
  `thinkingConfig: {"includeThoughts": true, "thinkingLevel": "LOW"}`),
  `sessionId` (numeric string).
- SSE chunks: `data: {"response": {"candidates": [...], "usageMetadata": ...,
  "modelVersion": ..., "responseId": ...}, "traceId": ..., "metadata": {}}`.
  Text arrived across chunks; the final chunk carried `thoughtSignature` and
  `finishReason: "STOP"`. Upstream sent no `[DONE]`; the stream ended at EOF.
- **Root cause of the earlier 403**: the `User-Agent`. With the native UA,
  `:streamGenerateContent?alt=sse` returned 200 both with and without `project`
  (3.6 s), and even `:generateContent` returned 200. Without it, every variant
  returned 403 "You do not have a valid license of this product". The project
  field and `X-Goog-User-Project` were not the deciding factors.

## Files changed

| File | Change | SHA-256 |
|---|---|---|
| `scripts/agy_eval_bridge.py` | SSE transport, native UA, no project/header, chunk merge, 4xx status mapping | `c95e54018ea67ea7708cd8d4e91423a85ad987685b46e8923bddf3e0ae43558c` |
| `docs/eval-backends.md` | transport, credential, and retry-status docs | `51d0cdf491be064b06e074143ace209c98efb43602b281b18383c3a25a6d45fb` |

Unchanged (hashes match the pre-change baseline):
`scripts/eval-with-backend.sh` `462e85dc…`, `scripts/check-backend.sh`
`165ac744…`, `evals/backends.json` `690d1592…` (version stays 1; no field
change needed). No Go files touched. Token is passed only through
`AINOVEL_BACKEND_API_KEY` inherited by the bridge process; no Secret Service
fallback was added and no token was written to disk, config, checkpoint, or log.

## Validation evidence

- `check-backend.sh` with runtime token: `OK`.
- Direct bridge POSTs with runtime token: non-stream `200` (content
  `HELLO_`, `finish_reason=length` at `max_tokens=64`), stream `200` with
  `data: [DONE]`.
- `timeout 900s ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci`
  → exit `124`; log `plans/reports/live-eval-20261128/sse-run1.log`:
  `architect_long` PASS, `architect_short` PASS, `writer_first_chapter`
  started, then cap reached. SHA-256 of log:
  `fbd1dc7c4546284bdea4ee6bc22cb436020c52deeab89cb5644a3701e0d65a0d`.
- Gate lines: **none**. `sse-run1.log` has no `Gate:` string.
- Run 2: not executed. Two consecutive clean runs: **no**.
- Stalled case artifact: `workspace/evals/20261128-210215/artifacts/writer_first_chapter/`.
  Its headless log ends at `21:16:11 +07:00` after `save_foundation[premise]`
  completed; no error line. `meta/usage.json` stops updating at `21:16:12`,
  i.e. no further LLM response was recorded before the cap.

## Unresolved questions

- Did the third case hang on an upstream SSE read, enter a retryable 502 loop,
  or simply need more than the 900 s cap (the harness flag was `20m`)? The
  bridge's `log_message()` is a no-op, so request-level timing was not
  captured; distinguishing these needs a scoped logging change (not done).
- The 64-token probe truncated output because thinking tokens consume the
  budget (`finish_reason=length`). Should the bridge pin a lower
  `thinkingLevel` or a `maxOutputTokens` floor for eval traffic?
- The native UA pins CLI version `1.5.19`/`cl=1031513713`; will a local CLI
  update change the eligibility signature?
- 5xx remains deliberately retryable (502); confirm this cannot reintroduce an
  unbounded loop for sustained upstream outages.

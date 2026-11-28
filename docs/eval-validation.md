# Eval validation record — 2026-11-28

Runnable record for the backend described in `docs/eval-backends.md`. All commands
were foreground and bounded with `timeout`; no detached waits.

## Commands run (from the worktree root)

```sh
# runtime token was exported into the environment first (never committed)
timeout 1500s ./scripts/eval-with-backend.sh --cases evals/cases/smoke/writer_first_chapter.json --timeout 20m --ci > plans/reports/live-eval-20261128/writer-retry.log 2>&1
timeout 1800s ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci > plans/reports/live-eval-20261128/final-run1.log 2>&1
timeout 1800s ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci > plans/reports/live-eval-20261128/final-run2.log 2>&1
```

Exit codes were `0` for all three. Elapsed: writer retry 306 s, full run 1
1237 s, full run 2 1145 s. Run 2 started only after run 1's Gate precondition
was verified with `grep -q`.

## Gate lines

- `final-run1.log`: `Gate: PASS  (3 cases, 0 hard fails, 0 warnings)`
- `final-run2.log`: `Gate: PASS  (3 cases, 0 hard fails, 0 warnings)`
- `writer-retry.log`: `Gate: PASS  (1 cases, 0 hard fails, 0 warnings)`

## Hashes (unchanged before and after every run)

| File | SHA-256 |
|---|---|
| `evals/backends.json` | `690d1592693ff136fdd8495bfca903d490c4011d99790c9d923b4b0069506c21` |
| `scripts/agy_eval_bridge.py` | `c95e54018ea67ea7708cd8d4e91423a85ad987685b46e8923bddf3e0ae43558c` |

## Credential rule

The Antigravity access token is read from Linux Secret Service
(`service=gemini`, `username=antigravity`) at run time and injected **only**
through `AINOVEL_BACKEND_API_KEY` in the process environment. It is never
written to a config, checkpoint, log, or commit; only the env-var *name* is
stored in `evals/backends.json` (`auth_env`).

## Transport

The bridge uses the native Antigravity endpoint
`streamGenerateContent?alt=sse` and sends the native CLI `User-Agent`
(`antigravity/cli/1.5.19 ... cl=1031513713; auth_method=consumer`). It omits
`project` and `X-Goog-User-Project`, and merges SSE `data:` chunks into one
normalized response. The native UA is required for consumer-account
eligibility.

Full evidence: `plans/reports/live-eval-20261128/final-validation.md`.

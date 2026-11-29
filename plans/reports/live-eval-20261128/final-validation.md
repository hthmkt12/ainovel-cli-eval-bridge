# Live eval — final validation

Date: 2026-11-28 (+07:00)
Target: `/home/hth/Màn hình nền/ainovel-cli-kentjuno-wt-eval-backends`
HEAD: `9b5c138c63077830491be8dbae98966bedb93c0a` (unchanged; no commit, push, PR, checkout)
Credential: current Antigravity access token read in-memory from Secret Service
(`service=gemini`, `username=antigravity`) and injected **only** via
`AINOVEL_BACKEND_API_KEY` at runtime. No token was written to disk, config,
checkpoint, or log. A stale bridge was killed before each run so the fresh
bridge process inherited the exported variable.

## Verdict

**Two consecutive clean runs: YES.** Both full smoke runs emitted
`Gate: PASS  (3 cases, 0 hard fails, 0 warnings)`. The stalled third case from
run 1 of the earlier session passed in 306 s when given a wrapper longer than
the 20 m per-case timeout — the previous `timeout 900s` cap was a premature
cutoff, not a backend hang. No bridge logging was added because the step-4
condition (still stalled after 25 min) was never met.

## Commands, exit codes, timings

All commands were foreground and bounded by explicit `timeout` wrappers.
Each run re-read the token into the environment first.

| Step | Command | Exit | Elapsed | Window (+07:00) |
|---|---|---:|---:|---|
| Writer retry | `timeout 1500s ./scripts/eval-with-backend.sh --cases evals/cases/smoke/writer_first_chapter.json --timeout 20m --ci > plans/reports/live-eval-20261128/writer-retry.log 2>&1` | 0 | 306 s (5m06s) | 21:21:06 → 21:26:12 |
| Full run 1 | `timeout 1800s ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci > plans/reports/live-eval-20261128/final-run1.log 2>&1` | 0 | 1237 s (20m37s) | 21:26:21 → 21:46:58 |
| Full run 2 | same as run 1, output `final-run2.log` | 0 | 1145 s (19m05s) | 21:47:06 → 22:06:11 |

Run 2 was started only after run 1's Gate precondition was verified with
`grep -q 'Gate: PASS  (3 cases, 0 hard fails, 0 warnings)' final-run1.log`
(precondition OK).

## Gate lines

- `writer-retry.log`: `Gate: PASS  (1 cases, 0 hard fails, 0 warnings)`
- `final-run1.log`: `Gate: PASS  (3 cases, 0 hard fails, 0 warnings)`
- `final-run2.log`: `Gate: PASS  (3 cases, 0 hard fails, 0 warnings)`

Each full log shows `architect_long` PASS, `architect_short` PASS,
`writer_first_chapter` PASS. No hard fails, no warnings.

## Hashes (unchanged before/after every run)

| File | SHA-256 |
|---|---|
| `evals/backends.json` | `690d1592693ff136fdd8495bfca903d490c4011d99790c9d923b4b0069506c21` |
| `scripts/agy_eval_bridge.py` | `c95e54018ea67ea7708cd8d4e91423a85ad987685b46e8923bddf3e0ae43558c` |

Captured in `hashes-before-final-run1.txt` and
`hashes-before-final-run2.txt`; `diff -u` reported identical, and post-run
re-hashing matched. No Go file, backends config, or docs were edited. No
step-4 bridge logging was needed.

Log hashes:

| Log | SHA-256 |
|---|---|
| `writer-retry.log` | `ebcd1b1c30bc324383734c00593faa576122846b79c853cc2f5336fdc9fecdf7` |
| `final-run1.log` | `4bca7dc3c0230ad12cf9e22c60b39de9679a50a86726d39c968dc5844be59191` |
| `final-run2.log` | `30b9dbbbba32c2d9b8239b6a1331abd5dfc30aabbe9d6e5182acd75b21a088dd` |

A token-pattern scan of the three logs found no credential material.

## Result paths

- Writer retry: `workspace/evals/20261128-212107/report.md`
- Full run 1: `workspace/evals/20261128-212622/report.md`
- Full run 2: `workspace/evals/20261128-214707/report.md`
- Earlier stalled artifact (unchanged, diagnostic only):
  `workspace/evals/20261128-210215/artifacts/writer_first_chapter/`

## Unresolved questions

- The original 21:16 halt in the earlier run was never instrumented. The
  writer case began at 21:15:09 and the `timeout 900s` cap fired at 21:17:15,
  so the case had only ~2 minutes of wall time before being killed; its 306 s
  standalone pass makes the premature cap the sufficient explanation. A true
  upstream stall was not observed, so no scoped bridge logging was added.
- The injected Secret Service token expired at 21:36:56, mid-run for both full
  runs, yet both passed. Whether the bridge's 401 path silently refreshed from
  the ACP cache or upstream accepted the token past expiry is not visible
  because `BridgeHandler.log_message()` is a no-op. The ACP refresh fallback
  was verified to work in a preflight probe (token held in memory only).
- Carried over from `sse-implementation.md`: the 64-token probe truncated
  output because thinking tokens consume the budget; no `maxOutputTokens`
  floor or `thinkingLevel` pin was added for eval traffic.
- Carried over: 5xx remains deliberately retryable (502); an unbounded retry
  loop under sustained upstream outage was not observed here but is not
  proven impossible.
- Carried over: the native UA pins CLI `1.5.19` / `cl=1031513713`; a local CLI
  update could change the eligibility signature.

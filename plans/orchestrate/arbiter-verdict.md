# Arbiter verdict — eval backends (run2)

Job: `arbiter-review`, attempt `278dea6c8b68785c5162a2c1776523e8`.
Worktree: `ainovel-cli-kentjuno-wt-eval-backends`. Effect: R0 observe.
Reviewed: `plans/orchestrate/implement-result.md`, `evals/backends.json`,
`scripts/agy_eval_bridge.py`, `scripts/eval-with-backend.sh`, `scripts/check-backend.sh`,
`docs/eval-backends.md`, git diff/status, and orchestrator artifacts in
`plans/reports/orchestrate-20261125-eval-backends-run2/`.
Only this file written by the arbiter. No commit, push, live eval, or endpoint contact.

## 1. Required jobs and expected artifacts

| Job | Expected output | Evidence | Result |
|---|---|---|---|
| `implement-eval-backends` | "Implementation report listing changed files, check results, assumptions" | `plans/orchestrate/implement-result.md` present; sha256 `acb22aef...f266` matches `run/implement-eval-backends/receipt.json` and `run/state.json` artifacts[]; `status=success`, `result_verdict=accepted`, `receipt_accepted=true` | PASS |
| `arbiter-review` | "Verdict with evidence: artifacts present, checks passed, contradictions/gaps listed" | This file, `plans/orchestrate/arbiter-verdict.md` (was `missing` in `advance2.json`, now created) | PASS |

All 9 owned paths of the implementer are present in worktree; no stray writes outside them
(`git status --porcelain`: 3 modified Go files + 6 untracked new files, all owned).

## 2. Failures / timeouts / permission / uncertainty

- Implementer reported one first-run `go test ./...` failure in pre-existing
  `TestEngine_ExitRaceRestoresPendingDispatch`, passing on full rerun and 5/5 isolated.
  Arbiter re-validation: uncached full suite and isolated 10/10 both pass — non-blocking.
- No permission errors. Arbiter writes confined to verdict file (R0).
- Internal 20m timeout is accounting-only (`runtimes.json` notes, `externalTimeout=false`);
  no force-cancellation or timeout failure occurred.
- Uncertainty confined to out-of-scope live validation (see §9); no uncertainty
  affecting the delivered static artifacts.

## 3. Contradictions

None found between `implement-result.md` claims and the files/diff. Verified:
- "gofmt whitespace only" in the 3 Go files — `git diff` shows only alignment/blank-line
  changes; no logic change.
- "no bytecode in repo" — arbiter `find . -name '*.pyc' -o -name '__pycache__'` empty.
- Check table matches arbiter re-runs (§4).
- No claim asserts a live eval was run.

## 4. Checks re-run by arbiter (all pass)

| Check | Result |
|---|---|
| `gofmt -l .` | exit 0, 0 lines |
| `go vet ./...` | exit 0 |
| `go test ./...` | exit 0 (cached) |
| `go test ./... -count=1` | exit 0 (uncached, all packages ok) |
| `go test ./internal/host -run '^TestEngine_ExitRaceRestoresPendingDispatch$' -count=10` | exit 0 (10/10, no flake reproduced) |
| `go build ./...` | exit 0 |
| `PYTHONPYCACHEPREFIX=/tmp/opencode/agy-pycache python3 -m py_compile scripts/agy_eval_bridge.py` | exit 0 |
| `bash -n scripts/check-backend.sh scripts/eval-with-backend.sh` | exit 0 |

## 5. Claims supported by paths / output / tests

- No secrets in tracked/new files: `git grep` over HEAD for `ghp_/sk-/AIza` patterns empty;
  scan of all 9 changed paths found only env-var *names* (`AINOVEL_BACKEND_API_KEY`),
  in-memory token handling, and dummy `api_key=local`. No token value present. ACP token
  cache was not read.
- Config contract (`evals/backends.json`): `version=1`, `default=agy-direct-low`,
  one backend with `id/kind/base_url/model/project/auth_env/timeout/health_path` matching
  the advisory values exactly, `harness{provider,model,bridge_url}` present. PASS.
- Bridge (`scripts/agy_eval_bridge.py`): schema sanitization via `DROP_SCHEMA_KEYS` +
  union-`type` flattening (`sanitize_schema` 172-187); role mapping and tool-name lookup
  (`build_contents` 204-278); `thoughtSignature` stored/replayed by functionCall id
  (`normalize_antigravity` 349-378, `build_contents` 248-252); `maxOutputTokens=min(...,64000)`
  (326-328); SSE chunks incl. tool_calls, finish_reason, usage and unconditional
  `data: [DONE]\n\n` (`sse_body` 528-576); plain JSON when `stream=false` (`json_body`
  579-606, `do_POST` 669-673); runtime token from `auth_env`, in-memory ACP refresh-token
  grant, one 401 refresh+retry, no token logging (`get_token` 147-169, `refresh_access_token`
  101-144, `post_json` 437-465, `log_message` 613-615). PASS by code inspection.
- Scripts: `check-backend.sh` is a thin `exec python3 ... --check` probe (OK/FAIL, no eval);
  `eval-with-backend.sh` starts bridge only when `/v1/models` is unreachable, writes temp
  config via `mktemp -d` under `$TMPDIR` (outside repo) with `provider=bridge`,
  `api_key=local`, `bridge_url`, `json_schema=false`, no `reasoning_effort`, honors
  `AINOVEL_BACKEND_ID`, then `exec go run ./cmd/ainovel-cli eval "$@" --config <temp>`.
  PASS.
- Docs (`docs/eval-backends.md`): usage, credential injection, health check,
  two-consecutive-clean-runs rule, no-secrets rule all present. PASS.
- Offline smoke-test claim is self-reported (no checked-in harness); behaviors confirmed
  directly by arbiter code review above, so not a gap.

## 6. Routes met capability / risk floors

`runtimes.json`: `implement-eval-backends` → internal/general, C2/R1, controls worktree
isolation + owned paths + no commit/push + deterministic checks; `arbiter-review` →
internal/code-reviewer, C3/R0, controls read-only + independent fresh context. Both meet
their floors; CLI routes were unverified/unavailable and the same-family internal fallback
is disclosed. PASS.

## 7. Runtime / agent availability revalidated

`runtimes.json` (observed 2026-11-25T16:20:18Z) marks `internal` `available`,
`authenticated=true`, agents include `general` and `code-reviewer`. Revalidated by this
arbiter actually executing on the internal runtime as the `code-reviewer` agent in a fresh
context; all six required checks ran successfully here. PASS.

## 8. Destructive actions approved and reversible

No destructive action taken: no commit, no push, no force-push, no history rewrite, no
deletions. Authority recorded as owner message `/ak-orchestrate làm cho tôi` 2026-11-25
following accepted `ak:advise` decisions. HEAD unchanged at
`9b5c138c63077830491be8dbae98966bedb93c0a` (= `base_revision`); no upstream set. All
worktree changes are reversible by discarding the worktree. PASS.

## 9. Unresolved questions (plainly listed)

- Two-consecutive-clean-runs validation was not performed (live eval / endpoint contact
  forbidden for this job); owner/orchestrator must run it.
- Real upstream Antigravity field-level compatibility (notably
  `functionResponse.response` shape and `thoughtSignature` placement) not verified against
  a live endpoint; requires a sanctioned eval run.
- Offline translation smoke test was self-reported by the implementer with no checked-in
  harness; arbiter confirmed behavior by source review instead of an executable artifact.

VERDICT: PASS

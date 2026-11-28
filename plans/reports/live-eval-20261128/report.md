# Live eval validation — 2026-11-28

Target: `/home/hth/Màn hình nền/ainovel-cli-kentjuno-wt-eval-backends`
Branch `orchestrate/eval-backends-20261125`, HEAD `9b5c138c63077830491be8dbae98966bedb93c0a` (unchanged).
No code, config, docs, or Go files modified. No commit/push/PR/branch change.

## Commands and results

| # | Command (run from TARGET) | Time (UTC / local) | Result |
|---|---|---|---|
| 1 | `./scripts/check-backend.sh` | 2026-11-28T12:47:08Z / 19:47:08+0700 | `OK` (single line), exit `0` |
| 2 | `sha256sum evals/backends.json scripts/agy_eval_bridge.py scripts/eval-with-backend.sh scripts/check-backend.sh` | 2026-11-28T12:47Z | hashes below |
| 3 | `./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci` | start 2026-11-28T12:47:23Z / 19:47:23+0700 | stalled; stopped by operator TERM ≈13:18:50Z / 20:18:50+0700, exit `143` |
| 4 | `kill 28419 28193 28205 28183` (compiled eval, `go run`, bridge, wrapper) | ≈2026-11-28T13:18:50Z | all processes gone, port 18082 free |

Run 1 stdout+stderr: `plans/reports/live-eval-20261128/run1.log`.
`Gate:` line: **none** (no gate, no result file produced).
Result paths: **none**. Only `workspace/evals/20261128-194724/artifacts/architect_long/{meta/run.json,logs/headless.log,.ainovel.lock}`.

### Hashes

Before run 1 (= after run 1 = after stop; unchanged):

```
690d1592693ff136fdd8495bfca903d490c4011d99790c9d923b4b0069506c21  evals/backends.json
9947823f336342bad3c07f81043e3946064ce70155734daf5abccaf0b7f6e45e  scripts/agy_eval_bridge.py
462e85dcee17c9bd3dd3a3a7982c190fddd4d109234f064c8d84a8ce0b9987d5  scripts/eval-with-backend.sh
165ac744b7e4b538c749c033846a330defb6997a2dfbc918265e10fd6c632ec9  scripts/check-backend.sh
```

Raw captures: `hashes-before-run1.txt`, `check-backend-1.out`, `timeline.txt`, `evidence-before-stop.txt`.

## Run 1 log (complete, 3 lines)

```
eval run 20261128-194724 · 3 cases · mode=single · variant=<none> · repeat=1

▶ architect_long (smoke)
```

### headless.log tail — run 1 (6 lines, same as prior stall point)

```
time=2026-11-28T19:47:24.287+07:00 level=INFO msg=日志会话开始 session=20261128T194724.287+0700-p28419 module=logger session_id=20261128T194724.287+0700-p28419
time=2026-11-28T19:47:24.287+07:00 level=INFO msg=启动 session=20261128T194724.287+0700-p28419 module=boot provider=bridge model=gemini-3.8-flash-low output=workspace/evals/20261128-194724/artifacts/architect_long
time=2026-11-28T19:47:24.292+07:00 level=INFO msg=模型就绪 session=20261128T194724.287+0700-p28419 module=boot summary="default=bridge/gemini-3.8-flash-low"
time=2026-11-28T19:47:24.293+07:00 level=INFO msg="上下文窗口（来自 provider 模型配置）" ... window=200000 source=model_config
time=2026-11-28T19:47:24.294+07:00 level=DEBUG msg=规则归一化协议选择 ... schema_fingerprint=154227f415fa
time=2026-11-28T19:47:24.521+07:00 level=INFO msg=模型元数据已就绪 ... count=211
```

### headless.log tail — 2026-11-25 prior run (6 lines)

```
time=2026-11-25T23:40:25.008+07:00 level=INFO msg=日志会话开始 session=20261125T234025.008+0700-p880587 module=logger ...
time=2026-11-25T23:40:25.009+07:00 level=INFO msg=启动 ... provider=bridge model=gemini-3.8-flash-low output=workspace/evals/20261125-234025/artifacts/architect_long
time=2026-11-25T23:40:25.009+07:00 level=INFO msg=模型元数据已就绪 ... count=210
time=2026-11-25T23:40:25.011+07:00 level=INFO msg=模型就绪 ... summary="default=bridge/gemini-3.8-flash-low"
time=2026-11-25T23:40:25.011+07:00 level=INFO msg="上下文窗口（来自 provider 模型配置）" ... window=200000 source=model_config
time=2026-11-25T23:40:25.011+07:00 level=DEBUG msg=规则归一化协议选择 ... schema_fingerprint=154227f415fa
```

### Process/port evidence at stall (before stop)

```
28183  S    bash -c ... ./scripts/eval-with-backend.sh --cases evals/cases/smoke --timeout 20m --ci > ... run1.log ...
28193  Sl   go run ./cmd/ainovel-cli eval --cases evals/cases/smoke --timeout 20m --ci --config /tmp/ainovel-eval-config.rgFhjF/config.json
28205  Sl   python3 .../scripts/agy_eval_bridge.py
28419  Sl   /home/hth/.cache/go-build/.../ainovel-cli eval --cases ... --config /tmp/ainovel-eval-config.rgFhjF/config.json
LISTEN 127.0.0.1:18082 users:(("python3",pid=28205,fd=3))
```

Bridge log had exactly one line: `bridge listening on 127.0.0.1:18082 (backend=agy-direct-low, model=gemini-3.8-flash-low)`.
No upstream error code observed; no HTTP 401/5xx recorded. No credential material printed (ACP cache used at runtime; nothing echoed, logged, copied, or committed). Redaction applied to all captured evidence.

## Diagnosis

- `check-backend.sh` passes (`OK`), so ACP token refresh and the Antigravity health endpoint work.
- Both the 2026-11-25 run and this run stop at the same point: immediately after rule normalization (`schema_fingerprint=154227f415fa`), before the first model call completes. The current run adds a later `模型元数据已就绪` line (count 211 vs 210) but still never reaches generation or a result.
- This is a **reproducible stall at the bridge/engine boundary on the first model call**, not a one-off external kill. The prior run was not killed by this session; the identical 6-line cutoff here rules out a transient kill as the cause.
- Unresolved: whether the bridge hangs **before sending** the upstream `generateContent` request, or **waits indefinitely** on an upstream response that never returns. Bridge `post_json` uses a 900 s upstream timeout and no per-request timeout is visible from the eval side, so a silent upstream response or a request-construction hang are both consistent with the evidence. Requires a bounded upstream probe in a follow-up; no code change made here.
- The earlier `3/3 PASS` belonged to a deleted temporary bridge and **cannot be counted** for the currently committed bridge.

## Two consecutive clean runs

**NO.** Run 1 produced no `Gate:` line and no result file; it stalled and was stopped. Run 2 was **not started** (precondition `Gate: PASS (3 cases, 0 hard fails, 0 warnings)` was never met). There are zero clean runs of the current bridge, therefore no two consecutive clean runs.

FINAL STATE: HEAD `9b5c138c63077830491be8dbae98966bedb93c0a`, no eval/bridge processes, port 18082 free, hashes unchanged, working tree identical to start.

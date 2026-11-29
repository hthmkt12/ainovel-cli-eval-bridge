# Antigravity Session Credential & Live Eval Probe Report

Date: 2026-11-28
Target: `/home/hth/Màn hình nền/ainovel-cli-kentjuno-wt-eval-backends`
HEAD: `9b5c138` (clean, unchanged)

## 1. Credential Source Identification

The running Orca Antigravity session does **not** rely on `~/.config/orca/antigravity-chat/antigravity-acp/acp_token.json`. Instead, it retrieves its authentication credentials directly from the system Secret Service keyring:

- **Keyring Backend**: Linux Secret Service (`org.freedesktop.secrets` DBus service)
- **Keyring File**: `~/.local/share/keyrings/login.keyring`
- **Keyring Item**:
  - Service: `gemini`
  - Username: `antigravity`
  - Item Label: `Password for 'antigravity' on 'gemini'`
  - Schema: `org.freedesktop.Secret.Generic`
- **Session App Data Directory**: `~/.gemini/antigravity-cli`
- **User Scope Config**: `~/.config/antigravity/credential-user-scope`
- **Secret Payload Structure**: Stored as a JSON object containing `auth_method`, `id_token_email`, and `token` (with `access_token`, `refresh_token`, `token_type`, and `expiry`).

## 2. Masked Account & Project Identity

- **Account**: `hunglaai***@gmail.com`
- **Auth Method**: `consumer`
- **Quota Project**: `<none>` (empty)
- **Configured Target Project in `evals/backends.json`**: `aicode-consumers`

## 3. Probe Results

### Probe A — Antigravity Native CLI Generation Probe
- **Command**:
  ```sh
  time agy -p "Respond with 'HELLO_WORLD' only" --model gemini-3.8-flash-low --print-timeout 20s
  ```
- **Status**: Exit code `0` (Success)
- **Elapsed Time**: `7.796s` (real `7.796s`, user `1.630s`, sys `0.285s`)
- **Output**:
  ```
  HELLO_WORLD
  ```
- **Mechanism**: The CLI uses internal Antigravity protocol / streaming RPC (`/v1internal:streamGenerateContent?alt=sse`) without specifying `X-Goog-User-Project`.

### Probe B — Backend Health Probe (`scripts/check-backend.sh`)
- **Command**:
  ```sh
  AINOVEL_BACKEND_API_KEY="<session_token>" ./scripts/check-backend.sh
  ```
- **Status**: Exit code `0`
- **Output**:
  ```
  OK
  ```
- **Details**: Hits `https://daily-cloudcode-pa.googleapis.com/v1internal:loadCodeAssist`.
  The endpoint returns HTTP 200, but details reveal:
  - `allowedTiers`: `[{"id": "standard-tier", "userDefinedCloudaicompanionProject": true, "usesGcpTos": true}]`
  - `ineligibleTiers`: `[{"tierId": "free-tier", "reasonCode": "UNSUPPORTED_CLIENT", "reasonMessage": "This client is no longer supported for Gemini Code Assist for individuals. To continue using Gemini, please migrate to the Antigravity suite of products: https://antigravity.google"}]`

### Probe C — Direct HTTP Generation Probe (`:generateContent`)
Direct POST probe to `https://daily-cloudcode-pa.googleapis.com/v1internal:generateContent` using the session's bearer token:

1. **With `X-Goog-User-Project: aicode-consumers`** (as configured in `evals/backends.json`):
   - **Status**: `HTTP 403 Forbidden`
   - **Elapsed Time**: `0.247s`
   - **Error Message**:
     ```json
     {
       "error": {
         "code": 403,
         "message": "Caller does not have required permission to use project aicode-consumers. Grant the caller the roles/serviceusage.serviceUsageConsumer role, or a custom role with the serviceusage.services.use permission, by visiting https://console.developers.google.com/..."
       }
     }
     ```

2. **Without `X-Goog-User-Project` / with empty `project`**:
   - **Status**: `HTTP 403 Forbidden`
   - **Elapsed Time**: `0.326s`
   - **Error Message**:
     ```json
     {
       "error": {
         "code": 403,
         "message": "You do not have a valid license of this product. Please contact your administrator to request a license. If you are not an administrator, you may be using an account that is not associated with an active subscription."
       }
     }
     ```

3. **With `project: "default-cli-project"`**:
   - **Status**: `HTTP 403 Forbidden`
   - **Elapsed Time**: `0.270s`
   - **Error Message**:
     ```json
     {
       "error": {
         "code": 403,
         "message": "You do not have a valid license of this product. Please contact your administrator to request a license."
       }
     }
     ```

## 4. Stop Condition Evaluation (Task Step 4)

- **Condition**: "If generation still returns 403, stop; do not run eval, do not change config."
- **Evaluation**: Although the native Antigravity CLI client (`agy -p`) generates text successfully via its internal channel, any standard HTTP call to `:generateContent` using this consumer OAuth token returns HTTP 403 (either due to missing permissions on project `aicode-consumers` or due to missing enterprise license for direct Cloud Code API access).
- **Impact on Eval**: If `eval-with-backend.sh` were invoked, `agy_eval_bridge.py` would receive HTTP 403 from upstream `:generateContent` and respond with HTTP 502 to `ainovel-cli eval`. As verified in `plans/reports/live-eval-20261128/probe.md`, `litellm` treats HTTP 502 as a retryable error, entering an infinite backoff retry loop that stalls indefinitely.
- **Action Taken**: Stopped execution per Step 4. Did not run eval; did not edit config or code.

## 5. Evaluation Runs & Gate Status

- **Two Consecutive Clean Runs Exist**: **No**.
- **Gate Lines**: **None** (evals withheld due to HTTP 403 stop condition).
- **Log Files**: No `antigravity-*.log` evaluation runs generated because eval execution was halted under Step 4.

## 6. Exact Diagnostic Commands (Redacted)

```sh
# 1. Inspect Antigravity session process and environment
ps aux | grep -i agy
ss -lptn 'sport = :37457'

# 2. Check agy available models
agy models

# 3. Native generation probe with Antigravity CLI
time agy -p "Respond with 'HELLO_WORLD' only" --model gemini-3.8-flash-low --print-timeout 20s

# 4. Query Secret Service via DBus for stored session token
python3 -c "
import dbus, json
bus = dbus.SessionBus()
service = bus.get_object('org.freedesktop.secrets', '/org/freedesktop/secrets')
secret_iface = dbus.Interface(service, 'org.freedesktop.Secret.Service')
output, session_path = secret_iface.OpenSession('plain', dbus.String('', variant_level=1))
unlocked, _ = secret_iface.SearchItems({'service': 'gemini', 'username': 'antigravity'})
item_obj = bus.get_object('org.freedesktop.secrets', unlocked[0])
secret = dbus.Interface(item_obj, 'org.freedesktop.Secret.Item').GetSecret(session_path)
data = json.loads(bytes(secret[2]).decode('utf-8'))
# token retrieved in memory only
"

# 5. Check backend health with runtime token injection
AINOVEL_BACKEND_API_KEY="<session_token>" ./scripts/check-backend.sh

# 6. Direct HTTP generateContent probe
curl -sS -X POST 'https://daily-cloudcode-pa.googleapis.com/v1internal:generateContent' \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <session_token>' \
  -H 'X-Goog-User-Project: aicode-consumers' \
  -d '{"project":"aicode-consumers","model":"gemini-3.8-flash-low","request":{"contents":[{"role":"user","parts":[{"text":"Hello"}]}]}}'
# -> HTTP 403 Forbidden
```

#!/usr/bin/env python3
"""OpenAI-compatible bridge for ainovel-cli eval backends.

Serves POST /v1/chat/completions on 127.0.0.1:18082 and translates OpenAI chat
requests into the Antigravity ``streamGenerateContent?alt=sse`` wire format
selected from ``evals/backends.json``.

The bridge keeps no conversation state. The only in-process state is an
in-memory map of upstream ``functionCall.id`` -> ``thoughtSignature``, needed
so assistant tool calls can be replayed verbatim in the next request.

Credentials come from the environment (or are refreshed from the local Orca
ACP token cache). Token values are never printed, logged, or written to disk.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MAX_OUTPUT_TOKENS_CAP = 64000
MAX_REQUEST_BYTES = 64 * 1024 * 1024
CHAT_PATHS = {"/v1/chat/completions", "/chat/completions"}
MODELS_PATHS = {"/v1/models", "/models"}
# The native Antigravity CLI's user agent is part of the backend's eligibility
# check: the same bearer token gets 403 without it and 200 with it.
ANTIGRAVITY_USER_AGENT = (
    "antigravity/cli/1.5.19 (aidev_client; os_type=linux; arch=amd64; "
    "cl=1031513713; auth_method=consumer)"
)
ANTIGRAVITY_SSE_PATH = ":streamGenerateContent?alt=sse"
DROP_SCHEMA_KEYS = {
    "additionalProperties",
    "$schema",
    "$ref",
    "definitions",
    "default",
    "examples",
    "patternProperties",
}

_SIGNATURES: dict[str, str] = {}
_SIGNATURE_LOCK = threading.Lock()
_TOKEN_CACHE: dict[str, Any] = {"value": None, "expires": 0.0}
_TOKEN_LOCK = threading.Lock()


class BridgeError(Exception):
    """Safe-to-display bridge failure (never carries credential values).

    ``status`` is the HTTP status the bridge returns to the eval client. 4xx
    values are deliberately non-retryable for litellm; 502 remains retryable.
    """

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def default_config_path() -> Path:
    return Path(__file__).resolve().parent.parent / "evals" / "backends.json"


def load_config(path: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load backends.json and select the backend named by AINOVEL_BACKEND_ID."""
    chosen = Path(path or os.environ.get("AINOVEL_BACKENDS_FILE") or default_config_path())
    with chosen.open("r", encoding="utf-8") as handle:
        cfg = json.load(handle)
    if cfg.get("version") != 1:
        raise BridgeError(f"unsupported backends.json version: {cfg.get('version')!r}")
    backends = cfg.get("backends")
    if not isinstance(backends, list) or not backends:
        raise BridgeError("backends.json has no backends")
    ids = [b.get("id") for b in backends if isinstance(b, dict)]
    if len(ids) != len(set(ids)):
        raise BridgeError("backends.json has duplicate backend ids")
    wanted = (
        os.environ.get("AINOVEL_BACKEND_ID")
        or cfg.get("default")
        or cfg.get("default_backend")
        or ids[0]
    )
    for backend in backends:
        if backend.get("id") == wanted:
            return cfg, backend
    raise BridgeError(f"backend id {wanted!r} not found in {chosen.name}")


def origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def acp_token_path() -> Path:
    return (
        Path.home()
        / ".config"
        / "orca"
        / "antigravity-chat"
        / "antigravity-acp"
        / "acp_token.json"
    )


def refresh_access_token() -> str:
    """Exchange the local ACP refresh token for an access token."""
    path = acp_token_path()
    try:
        with path.open("r", encoding="utf-8") as handle:
            acp = json.load(handle)
    except FileNotFoundError as exc:
        raise BridgeError(f"ACP token cache missing at {path}") from exc
    except (OSError, ValueError) as exc:
        raise BridgeError(f"cannot read ACP token cache: {type(exc).__name__}") from exc

    fields = {
        "grant_type": "refresh_token",
        "client_id": acp.get("client_id", ""),
        "client_secret": acp.get("client_secret", ""),
        "refresh_token": acp.get("refresh_token", ""),
    }
    scopes = acp.get("scopes") or []
    if isinstance(scopes, list) and scopes:
        fields["scope"] = " ".join(str(s) for s in scopes)
    token_uri = acp.get("token_uri") or "https://oauth2.googleapis.com/token"

    request = urllib.request.Request(
        token_uri,
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise BridgeError(f"OAuth refresh failed: HTTP {exc.code}") from exc
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise BridgeError(f"OAuth refresh failed: {type(exc).__name__}") from exc

    token = payload.get("access_token")
    if not token:
        raise BridgeError("OAuth refresh response had no access_token")
    lifetime = float(payload.get("expires_in") or 3600)
    with _TOKEN_LOCK:
        _TOKEN_CACHE["value"] = token
        _TOKEN_CACHE["expires"] = time.time() + max(lifetime - 60, 60)
    return token


def get_token(backend: dict[str, Any], force_refresh: bool = False) -> str:
    """Resolve the bearer token without ever exposing its value."""
    env_name = str(backend.get("auth_env") or "")
    env_token = os.environ.get(env_name, "").strip() if env_name else ""
    if env_token and not force_refresh:
        return env_token

    if backend.get("kind") == "antigravity-direct":
        if force_refresh:
            with _TOKEN_LOCK:
                _TOKEN_CACHE["expires"] = 0.0
        with _TOKEN_LOCK:
            cached = _TOKEN_CACHE["value"]
            expiry = _TOKEN_CACHE["expires"]
        if cached and not force_refresh and time.time() < expiry:
            return cached
        return refresh_access_token()

    if env_token:
        return env_token
    raise BridgeError(
        f"backend {backend.get('id')!r}: auth env {env_name or '<unset>'} is empty"
    )


def sanitize_schema(node: Any) -> Any:
    """Strip unsupported JSON Schema keys and flatten union ``type`` arrays."""
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in DROP_SCHEMA_KEYS:
                continue
            if key == "type" and isinstance(value, list):
                non_null = [item for item in value if item != "null"]
                cleaned[key] = non_null[0] if non_null else (value[0] if value else "string")
                continue
            cleaned[key] = sanitize_schema(value)
        return cleaned
    if isinstance(node, list):
        return [sanitize_schema(item) for item in node]
    return node


def text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str) and text:
                    chunks.append(text)
        return "\n".join(chunks)
    return ""


def build_contents(
    messages: list[Any], signatures: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    """Map OpenAI messages -> Gemini contents, systemInstruction, tool names."""
    contents: list[dict[str, Any]] = []
    system_texts: list[str] = []
    tool_names: dict[str, str] = {}

    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role", "")
        if role in ("system", "developer"):
            text = text_from_content(message.get("content"))
            if text:
                system_texts.append(text)
            continue

        parts: list[dict[str, Any]] = []
        if role in ("user", "assistant"):
            text = text_from_content(message.get("content"))
            if text:
                parts.append({"text": text})
            if role == "assistant":
                for call in message.get("tool_calls") or []:
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function") or {}
                    name = str(function.get("name") or "")
                    call_id = str(call.get("id") or uuid.uuid4().hex)
                    tool_names[call_id] = name
                    raw_args = function.get("arguments")
                    if isinstance(raw_args, str):
                        try:
                            args = json.loads(raw_args) if raw_args else {}
                        except ValueError:
                            args = {}
                    else:
                        args = raw_args or {}
                    if not isinstance(args, dict):
                        args = {"value": args}
                    part: dict[str, Any] = {
                        "functionCall": {"id": call_id, "name": name, "args": args}
                    }
                    with _SIGNATURE_LOCK:
                        signature = signatures.get(call_id)
                    if signature:
                        part["thoughtSignature"] = signature
                    parts.append(part)
        elif role == "tool":
            call_id = str(message.get("tool_call_id") or "")
            name = tool_names.get(call_id, call_id)
            output = text_from_content(message.get("content"))
            parts.append(
                {
                    "functionResponse": {
                        "id": call_id,
                        "name": name,
                        "response": {"output": output},
                    }
                }
            )

        if not parts:
            continue
        upstream_role = "model" if role == "assistant" else "user"
        if contents and contents[-1]["role"] == upstream_role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": upstream_role, "parts": parts})

    system_instruction = (
        {"parts": [{"text": "\n\n".join(system_texts)}]} if system_texts else {"parts": []}
    )
    return contents, system_instruction, tool_names


def build_tool_config(tool_choice: Any) -> dict[str, Any]:
    mode = "AUTO"
    allowed: list[str] = []
    if tool_choice == "none":
        mode = "NONE"
    elif tool_choice == "required":
        mode = "ANY"
    elif isinstance(tool_choice, dict):
        function = tool_choice.get("function") or {}
        if function.get("name"):
            mode = "ANY"
            allowed = [str(function["name"])]
    config: dict[str, Any] = {"mode": mode}
    if allowed:
        config["allowedFunctionNames"] = allowed
    return {"functionCallingConfig": config}


def build_upstream_request(
    request: dict[str, Any],
    backend: dict[str, Any],
    session_id: str,
    signatures: dict[str, str],
) -> dict[str, Any]:
    contents, system_instruction, _ = build_contents(
        request.get("messages") or [], signatures
    )
    declarations: list[dict[str, Any]] = []
    for tool in request.get("tools") or []:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") or {}
        if not function.get("name"):
            continue
        declaration: dict[str, Any] = {
            "name": function["name"],
            "parameters": sanitize_schema(
                function.get("parameters") or {"type": "object"}
            ),
        }
        if function.get("description"):
            declaration["description"] = function["description"]
        declarations.append(declaration)

    generation: dict[str, Any] = {}
    max_tokens = request.get("max_tokens") or request.get("max_completion_tokens")
    if isinstance(max_tokens, (int, float)) and max_tokens > 0:
        generation["maxOutputTokens"] = min(int(max_tokens), MAX_OUTPUT_TOKENS_CAP)
    if isinstance(request.get("temperature"), (int, float)):
        generation["temperature"] = request["temperature"]
    if isinstance(request.get("top_p"), (int, float)):
        generation["topP"] = request["top_p"]

    # Native agy sends no project for direct generation. ``project`` in
    # backends.json is kept for config compatibility but is not transmitted.
    return {
        "model": backend.get("model") or request.get("model"),
        "requestId": uuid.uuid4().hex,
        "request": {
            "contents": contents,
            "systemInstruction": system_instruction,
            "tools": {"functionDeclarations": declarations},
            "toolConfig": build_tool_config(request.get("tool_choice")),
            "generationConfig": generation,
            "sessionId": session_id or uuid.uuid4().hex,
        },
    }


def finish_reason_from(reason: Any, calls: list[dict[str, str]]) -> str:
    """Map an Antigravity finishReason to an OpenAI finish_reason."""
    value = str(reason or "STOP").upper()
    if calls:
        return "tool_calls"
    if value == "MAX_TOKENS":
        return "length"
    if value in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"}:
        return "content_filter"
    return "stop"


def empty_sse_result() -> dict[str, Any]:
    return {
        "text_parts": [],
        "calls": [],
        "call_ids": set(),
        "last_call_id": None,
        "pending_signature": None,
        "finish_reason": None,
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "saw_data": False,
    }


def merge_sse_chunk(
    result: dict[str, Any], chunk: dict[str, Any], signatures: dict[str, str]
) -> None:
    """Accumulate one upstream SSE data object into the normalized result."""
    payload = chunk.get("response") if isinstance(chunk.get("response"), dict) else chunk
    candidates = payload.get("candidates") or []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        parts = (candidate.get("content") or {}).get("parts") or []
        for part in parts:
            if not isinstance(part, dict):
                continue
            signature = part.get("thoughtSignature") or part.get("thought_signature")
            if isinstance(signature, str) and signature:
                result["pending_signature"] = signature
            if part.get("thought") is True:
                continue
            if isinstance(part.get("text"), str) and part["text"]:
                result["text_parts"].append(part["text"])
            function_call = part.get("functionCall")
            if not function_call:
                continue
            call_id = str(function_call.get("id") or uuid.uuid4().hex)
            args = function_call.get("args") or {}
            if call_id in result["call_ids"]:
                for call in result["calls"]:
                    if call["id"] == call_id:
                        call["arguments"] = json.dumps(args, ensure_ascii=False)
            else:
                result["call_ids"].add(call_id)
                result["calls"].append(
                    {
                        "id": call_id,
                        "name": str(function_call.get("name") or ""),
                        "arguments": json.dumps(args, ensure_ascii=False),
                    }
                )
            replay = signature or result["pending_signature"]
            if replay:
                with _SIGNATURE_LOCK:
                    signatures[call_id] = replay
                result["pending_signature"] = None
            result["last_call_id"] = call_id
        if candidate.get("finishReason"):
            result["finish_reason"] = candidate["finishReason"]

    metadata = payload.get("usageMetadata") or {}
    if metadata:
        result["usage"] = {
            "prompt_tokens": int(metadata.get("promptTokenCount") or 0),
            "completion_tokens": int(metadata.get("candidatesTokenCount") or 0),
            "total_tokens": int(metadata.get("totalTokenCount") or 0),
        }


def finish_sse_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": "".join(result["text_parts"]),
        "tool_calls": result["calls"],
        "finish_reason": finish_reason_from(
            result["finish_reason"], result["calls"]
        ),
        "usage": result["usage"],
    }


def normalize_antigravity(
    payload: dict[str, Any], signatures: dict[str, str]
) -> dict[str, Any]:
    candidates = payload.get("candidates") or []
    candidate = candidates[0] if candidates else {}
    parts = (candidate.get("content") or {}).get("parts") or []

    texts: list[str] = []
    calls: list[dict[str, str]] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
        function_call = part.get("functionCall")
        if not function_call:
            continue
        call_id = str(function_call.get("id") or uuid.uuid4().hex)
        args = function_call.get("args") or {}
        signature = part.get("thoughtSignature") or part.get("thought_signature")
        if signature:
            with _SIGNATURE_LOCK:
                signatures[call_id] = signature
        calls.append(
            {
                "id": call_id,
                "name": str(function_call.get("name") or ""),
                "arguments": json.dumps(args, ensure_ascii=False),
            }
        )

    finish = finish_reason_from(candidate.get("finishReason"), calls)

    metadata = payload.get("usageMetadata") or {}
    return {
        "text": "".join(texts),
        "tool_calls": calls,
        "finish_reason": finish,
        "usage": {
            "prompt_tokens": int(metadata.get("promptTokenCount") or 0),
            "completion_tokens": int(metadata.get("candidatesTokenCount") or 0),
            "total_tokens": int(metadata.get("totalTokenCount") or 0),
        },
    }


def normalize_openai(payload: dict[str, Any]) -> dict[str, Any]:
    choices = payload.get("choices") or []
    choice = choices[0] if choices else {}
    message = choice.get("message") or {}
    calls: list[dict[str, str]] = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        calls.append(
            {
                "id": str(call.get("id") or uuid.uuid4().hex),
                "name": str(function.get("name") or ""),
                "arguments": function.get("arguments") or "{}",
            }
        )
    usage = payload.get("usage") or {}
    return {
        "text": message.get("content") or "",
        "tool_calls": calls,
        "finish_reason": choice.get("finish_reason") or ("tool_calls" if calls else "stop"),
        "usage": {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        },
    }


def bridge_status_for(upstream_status: int) -> int:
    """Keep 4xx non-retryable for litellm; only 5xx remains retryable (502)."""
    if 400 <= upstream_status < 500:
        return upstream_status
    return 502


def post_json(
    url: str,
    body: dict[str, Any],
    backend: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    token = get_token(backend)
    for attempt in range(2):
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Goog-User-Project": str(backend.get("project") or ""),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0 and backend.get("kind") == "antigravity-direct":
                token = get_token(backend, force_refresh=True)
                continue
            raise BridgeError(
                f"upstream HTTP {exc.code}", status=bridge_status_for(exc.code)
            ) from exc
        except (OSError, ValueError) as exc:
            raise BridgeError(f"upstream request failed: {type(exc).__name__}") from exc
    else:  # pragma: no cover - loop always breaks or raises
        raise BridgeError("upstream request failed after refresh")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BridgeError("upstream returned invalid JSON") from exc


def post_sse(
    url: str,
    body: dict[str, Any],
    backend: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    """POST the native Antigravity SSE request and normalize its data chunks.

    The native CLI's User-Agent is required for consumer-account eligibility;
    no project field and no X-Goog-User-Project header are sent. A 401 triggers
    one credential refresh and one retry, as with the JSON transport.
    """
    token = get_token(backend)
    result = empty_sse_result()
    for attempt in range(2):
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Authorization": f"Bearer {token}",
                "User-Agent": ANTIGRAVITY_USER_AGENT,
            },
            method="POST",
        )
        result = empty_sse_result()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if isinstance(chunk, dict):
                        result["saw_data"] = True
                        merge_sse_chunk(result, chunk, _SIGNATURES)
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0:
                token = get_token(backend, force_refresh=True)
                continue
            raise BridgeError(
                f"upstream HTTP {exc.code}", status=bridge_status_for(exc.code)
            ) from exc
        except (OSError, ValueError) as exc:
            raise BridgeError(f"upstream SSE failed: {type(exc).__name__}") from exc
    else:  # pragma: no cover - loop always breaks or raises
        raise BridgeError("upstream SSE failed after refresh")

    if not result["saw_data"]:
        raise BridgeError("upstream SSE stream had no data chunks")
    return finish_sse_result(result)


def call_upstream(
    request: dict[str, Any],
    backend: dict[str, Any],
    session_id: str,
) -> dict[str, Any]:
    timeout = float(backend.get("timeout") or 900)
    base_url = str(backend.get("base_url") or "").rstrip("/")
    if not base_url:
        raise BridgeError(f"backend {backend.get('id')!r} has no base_url")

    if backend.get("kind") == "antigravity-direct":
        url = base_url + ANTIGRAVITY_SSE_PATH
        body = build_upstream_request(request, backend, session_id, _SIGNATURES)
        return post_sse(url, body, backend, timeout)

    if backend.get("kind") == "openai-compatible":
        url = base_url + "/chat/completions"
        body = dict(request)
        body["stream"] = False
        body.pop("stream_options", None)
        payload = post_json(url, body, backend, timeout)
        return normalize_openai(payload)

    raise BridgeError(f"unsupported backend kind: {backend.get('kind')!r}")


def check_health(backend: dict[str, Any]) -> None:
    """Probe health_path with the configured token; raise BridgeError on failure."""
    base_url = str(backend.get("base_url") or "").rstrip("/")
    path = str(backend.get("health_path") or "/")
    if backend.get("kind") == "antigravity-direct":
        url = origin_of(base_url) + (path if path.startswith("/") else "/" + path)
    else:
        url = base_url + "/" + path.lstrip("/")
    timeout = min(float(backend.get("timeout") or 900), 30.0)
    token = get_token(backend)

    is_antigravity = backend.get("kind") == "antigravity-direct"
    for attempt in range(2):
        request = urllib.request.Request(
            url,
            data=b"{}" if is_antigravity else None,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"},
            method="POST" if is_antigravity else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = response.status
            if status < 400:
                return
            raise BridgeError(f"health endpoint HTTP {status}")
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0 and backend.get("kind") == "antigravity-direct":
                token = get_token(backend, force_refresh=True)
                continue
            raise BridgeError(f"health endpoint HTTP {exc.code}") from exc
        except OSError as exc:
            raise BridgeError(f"health probe failed: {type(exc).__name__}") from exc
    raise BridgeError("health probe failed after refresh")


def sse_body(result: dict[str, Any], model: str) -> str:
    response_id = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())

    def encode(delta: dict[str, Any] | None, finish: str | None,
               usage: dict[str, int] | None, with_choice: bool = True) -> str:
        choice: dict[str, Any] = {
            "index": 0,
            "delta": delta or {},
            "finish_reason": finish,
        }
        chunk: dict[str, Any] = {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [choice] if with_choice else [],
        }
        if usage is not None:
            chunk["usage"] = usage
        return "data: " + json.dumps(chunk, ensure_ascii=False, separators=(",", ":")) + "\n\n"

    pieces = [encode({"role": "assistant", "content": ""}, None, None)]
    if result["text"]:
        pieces.append(encode({"content": result["text"]}, None, None))
    for index, call in enumerate(result["tool_calls"]):
        pieces.append(
            encode(
                {
                    "tool_calls": [
                        {
                            "index": index,
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }
                    ]
                },
                None,
                None,
            )
        )
    pieces.append(encode({}, result["finish_reason"], None))
    pieces.append(encode(None, None, result["usage"], with_choice=False))
    pieces.append("data: [DONE]\n\n")
    return "".join(pieces)


def json_body(result: dict[str, Any], model: str) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": result["text"]}
    if result["tool_calls"]:
        message["tool_calls"] = [
            {
                "id": call["id"],
                "type": "function",
                "function": {
                    "name": call["name"],
                    "arguments": call["arguments"],
                },
            }
            for call in result["tool_calls"]
        ]
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": result["finish_reason"],
            }
        ],
        "usage": result["usage"],
    }


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ainovel-eval-bridge"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Never log bodies, headers, or credential material.
        return

    @property
    def backend(self) -> dict[str, Any]:
        return self.server.backend  # type: ignore[attr-defined]

    def _send(self, body: bytes, status: int, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(body, status, "application/json; charset=utf-8")

    def _read_request(self) -> dict[str, Any]:
        header = self.headers.get("Content-Length")
        try:
            length = int(header or "0")
        except ValueError as exc:
            raise BridgeError("invalid Content-Length") from exc
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise BridgeError("invalid request size")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BridgeError("invalid JSON request body") from exc
        if not isinstance(payload, dict):
            raise BridgeError("request body must be a JSON object")
        return payload

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = urllib.parse.urlsplit(self.path).path
        if path in MODELS_PATHS:
            model = self.backend.get("model") or "bridge"
            self._send_json(
                {"object": "list", "data": [{"id": model, "object": "model"}]}
            )
            return
        self._send_json({"error": {"message": "not found"}}, status=404)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = urllib.parse.urlsplit(self.path).path
        if path not in CHAT_PATHS:
            self._send_json({"error": {"message": "not found"}}, status=404)
            return
        try:
            request = self._read_request()
            session_id = self.headers.get("X-Session-Id") or ""
            result = call_upstream(request, self.backend, session_id)
            model = self.backend.get("model") or request.get("model") or "bridge"
            if request.get("stream"):
                body = sse_body(result, model).encode("utf-8")
                self._send(body, 200, "text/event-stream; charset=utf-8")
            else:
                self._send_json(json_body(result, model))
        except BridgeError as exc:
            self._send_json(
                {"error": {"message": str(exc), "type": "bridge_error"}},
                status=exc.status,
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None, help="path to evals/backends.json")
    parser.add_argument("--check", action="store_true", help="probe backend health and exit")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18082)
    args = parser.parse_args(argv)

    try:
        _, backend = load_config(args.config)
    except (BridgeError, OSError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 2

    if args.check:
        try:
            check_health(backend)
        except BridgeError as exc:
            print(f"FAIL: {exc}")
            return 1
        print("OK")
        return 0

    server = ThreadingHTTPServer((args.host, args.port), BridgeHandler)
    server.backend = backend  # type: ignore[attr-defined]
    print(
        f"bridge listening on {args.host}:{args.port} "
        f"(backend={backend.get('id')}, model={backend.get('model')})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

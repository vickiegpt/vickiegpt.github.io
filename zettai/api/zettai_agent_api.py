#!/usr/bin/env python3
"""Tiny Zettai Agent API preview server.

This intentionally uses only the Python standard library so it can run on the
Lanxin board without first installing a web framework. It is an MVP boundary:
OAuth/session/token/metering are real, while the Sandlock executor is a stub
that can be swapped for the RISC-V runtime worker.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def now() -> int:
    return int(time.time())


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


class Config:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.db_path = Path(os.getenv("ZETTAI_DB", "./zettai_agent_api.sqlite3"))
        self.static_root = Path(os.getenv("ZETTAI_STATIC_ROOT", ".")).resolve()
        self.public_url = os.getenv("ZETTAI_PUBLIC_URL", f"http://127.0.0.1:{port}").rstrip("/")
        self.frontend_url = os.getenv("ZETTAI_FRONTEND_URL", f"{self.public_url}/agent-api/").rstrip("/")
        self.cookie_name = os.getenv("ZETTAI_COOKIE_NAME", "zettai_session")
        self.cookie_domain = os.getenv("ZETTAI_COOKIE_DOMAIN", "")
        self.dev_login = os.getenv("ZETTAI_DEV_LOGIN", "1") == "1"
        self.dev_pack_tokens = env_int("ZETTAI_DEV_PACK_TOKENS", 100000)
        self.run_token_cost = env_int("ZETTAI_RUN_TOKEN_COST", 10)
        self.github_client_id = os.getenv("GITHUB_CLIENT_ID", "")
        self.github_client_secret = os.getenv("GITHUB_CLIENT_SECRET", "")
        self.google_client_id = os.getenv("GOOGLE_CLIENT_ID", "")
        self.google_client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "")
        self.stripe_secret_key = os.getenv("STRIPE_SECRET_KEY", "")
        self.stripe_price_starter = os.getenv("STRIPE_PRICE_STARTER", "")
        self.stripe_success_url = os.getenv("STRIPE_SUCCESS_URL", f"{self.frontend_url}?checkout=success")
        self.stripe_cancel_url = os.getenv("STRIPE_CANCEL_URL", f"{self.frontend_url}?checkout=cancel")
        self.dev_login_secret = os.getenv("ZETTAI_DEV_LOGIN_SECRET", "")
        # AWS Marketplace (SaaS API-based AI agent listing). All calls use SigV4
        # with long-lived IAM user keys; region is fixed by AWS to us-east-1.
        self.aws_region = os.getenv("AWS_MP_REGION", "us-east-1")
        self.aws_access_key = os.getenv("AWS_ACCESS_KEY_ID", "")
        self.aws_secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "")
        self.aws_product_code = os.getenv("AWS_MP_PRODUCT_CODE", "")
        # Shared secret embedded in the SNS webhook path: /aws/sns/<secret>.
        # Stdlib cannot verify SNS message signatures, so the unguessable path
        # plus a TopicArn allowlist is the authentication boundary.
        self.aws_sns_secret = os.getenv("ZETTAI_AWS_SNS_SECRET", "")
        self.aws_topic_arns = env_list("ZETTAI_AWS_SNS_TOPIC_ARNS", [])
        # Zettai run-tokens granted per entitlement unit when a contract
        # activates or renews (0 disables automatic grants).
        self.aws_entitlement_grant = env_int("ZETTAI_AWS_ENTITLEMENT_TOKENS", 0)
        # ZettAgent LLM upstream: an OpenAI-compatible server (llama-server /
        # vLLM). Usage is charged post-hoc at llm_token_rate balance-units per
        # model token from the upstream usage object, so balances may dip
        # negative on the final request.
        self.llm_upstream = os.getenv("ZETTAI_LLM_UPSTREAM", "").rstrip("/")
        self.llm_upstream_key = os.getenv("ZETTAI_LLM_UPSTREAM_KEY", "")
        self.llm_token_rate = env_int("ZETTAI_LLM_TOKEN_RATE", 1)
        self.llm_timeout = env_int("ZETTAI_LLM_TIMEOUT", 600)
        self.sandlock_bin = os.getenv("ZETTAI_SANDLOCK_BIN", "")
        self.sandbox_root = Path(os.getenv("ZETTAI_SANDBOX_ROOT", str(self.db_path.parent / "sandboxes")))
        self.sandbox_timeout = env_int("ZETTAI_SANDBOX_TIMEOUT", 30)
        self.sandbox_max_timeout = env_int("ZETTAI_SANDBOX_MAX_TIMEOUT", 120)
        self.sandbox_output_limit = env_int("ZETTAI_SANDBOX_OUTPUT_LIMIT", 128 * 1024)
        self.sandbox_max_memory = os.getenv("ZETTAI_SANDBOX_MAX_MEMORY", "512M")
        self.sandbox_max_processes = env_int("ZETTAI_SANDBOX_MAX_PROCESSES", 32)
        self.sandbox_default_readable = env_list(
            "ZETTAI_SANDBOX_READABLE",
            ["/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/dev"],
        )
        self.sandbox_allow_degraded = env_list(
            "ZETTAI_SANDBOX_ALLOW_DEGRADED",
            ["fs-ioctl-dev", "signal-scope", "abstract-unix-socket-scope"],
        )
        self.opencode_base_url = os.getenv("ZETTAI_OPENCODE_BASE_URL", "http://127.0.0.1:4096").rstrip("/")
        self.opencode_username = os.getenv("ZETTAI_OPENCODE_USERNAME", "opencode")
        self.opencode_password = os.getenv("ZETTAI_OPENCODE_PASSWORD", "")
        self.opencode_directory = os.getenv("ZETTAI_OPENCODE_DIRECTORY", str(self.static_root))
        self.opencode_timeout = env_int("ZETTAI_OPENCODE_TIMEOUT", 120)
        self.opencode_token_cost = env_int("ZETTAI_OPENCODE_TOKEN_COST", self.run_token_cost)

    def callback_url(self, provider: str) -> str:
        return f"{self.public_url}/auth/{provider}/callback"


CFG: Config


def sandlock_executable() -> str | None:
    if CFG.sandlock_bin:
        expanded = os.path.expanduser(CFG.sandlock_bin)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
        found = shutil.which(CFG.sandlock_bin)
        if found:
            return found
        return None
    return shutil.which("sandlock")


def executor_status() -> dict[str, Any]:
    path = sandlock_executable()
    return {
        "mode": "sandlock-cli",
        "available": bool(path),
        "sandlock_bin": path or CFG.sandlock_bin or "sandlock",
        "sandbox_root": str(CFG.sandbox_root),
        "default_timeout": CFG.sandbox_timeout,
        "default_max_memory": CFG.sandbox_max_memory,
    }


SCHEMA = (
    """
    create table if not exists users (
        id integer primary key autoincrement,
        provider text not null,
        external_id text not null,
        email text not null,
        name text not null default '',
        token_balance integer not null default 0,
        created_at integer not null,
        unique(provider, external_id)
    )
    """,
    """
    create table if not exists sessions (
        token_hash text primary key,
        user_id integer not null,
        expires_at integer not null,
        created_at integer not null
    )
    """,
    """
    create table if not exists api_tokens (
        id integer primary key autoincrement,
        token_hash text not null unique,
        prefix text not null,
        user_id integer not null,
        name text not null,
        created_at integer not null,
        revoked_at integer
    )
    """,
    """
    create table if not exists usage_events (
        id integer primary key autoincrement,
        user_id integer not null,
        api_token_id integer not null,
        endpoint text not null,
        tokens_used integer not null,
        request_json text not null,
        created_at integer not null
    )
    """,
    """
    create table if not exists oauth_states (
        state text primary key,
        provider text not null,
        created_at integer not null
    )
    """,
    """
    create table if not exists purchases (
        id integer primary key autoincrement,
        user_id integer not null,
        provider text not null,
        external_id text not null,
        tokens integer not null,
        created_at integer not null
    )
    """,
    """
    create table if not exists aws_registrations (
        id integer primary key autoincrement,
        secret_hash text not null unique,
        customer_identifier text not null,
        aws_account_id text not null default '',
        product_code text not null,
        linked_user_id integer,
        created_at integer not null
    )
    """,
    """
    create table if not exists aws_subscriptions (
        customer_identifier text primary key,
        aws_account_id text not null default '',
        product_code text not null,
        user_id integer,
        status text not null default 'pending',
        entitlements_json text not null default '[]',
        created_at integer not null,
        updated_at integer not null
    )
    """,
)


def connect() -> sqlite3.Connection:
    CFG.db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(CFG.db_path)
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode=wal")
    con.execute("pragma busy_timeout=5000")
    return con


def init_db() -> None:
    with connect() as con:
        for stmt in SCHEMA:
            con.execute(stmt)


def upsert_user(provider: str, external_id: str, email: str, name: str) -> sqlite3.Row:
    with connect() as con:
        row = con.execute(
            "select * from users where provider=? and external_id=?",
            (provider, external_id),
        ).fetchone()
        if row:
            con.execute(
                "update users set email=?, name=? where id=?",
                (email, name, row["id"]),
            )
            return con.execute("select * from users where id=?", (row["id"],)).fetchone()
        cur = con.execute(
            """
            insert into users(provider, external_id, email, name, token_balance, created_at)
            values(?, ?, ?, ?, ?, ?)
            """,
            (provider, external_id, email, name, 1000, now()),
        )
        return con.execute("select * from users where id=?", (cur.lastrowid,)).fetchone()


def create_session(user_id: int) -> str:
    token = "zs_" + secrets.token_urlsafe(32)
    expires = now() + 30 * 24 * 60 * 60
    with connect() as con:
        con.execute(
            "insert into sessions(token_hash, user_id, expires_at, created_at) values(?, ?, ?, ?)",
            (sha256_hex(token), user_id, expires, now()),
        )
    return token


def request_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        return {}
    raw = handler.rfile.read(min(length, 2 * 1024 * 1024))
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("invalid JSON body") from exc
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


def request_form(handler: BaseHTTPRequestHandler) -> dict[str, str]:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        return {}
    raw = handler.rfile.read(min(length, 256 * 1024)).decode("utf-8", errors="replace")
    return {key: values[0] for key, values in urllib.parse.parse_qs(raw).items() if values}


def request_body(handler: BaseHTTPRequestHandler, limit: int = 512 * 1024) -> bytes:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        return b""
    return handler.rfile.read(min(length, limit))


def http_json(url: str, data: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
    body = None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=body, headers=req_headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


class OpenCodeUpstreamError(RuntimeError):
    def __init__(self, status: int, payload: Any) -> None:
        super().__init__(f"opencode returned HTTP {status}")
        self.status = status
        self.payload = payload


def opencode_config_status() -> dict[str, Any]:
    return {
        "base_url": CFG.opencode_base_url,
        "directory": CFG.opencode_directory,
        "auth": bool(CFG.opencode_password),
        "default_timeout": CFG.opencode_timeout,
    }


def opencode_headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if CFG.opencode_password:
        token = base64.b64encode(f"{CFG.opencode_username}:{CFG.opencode_password}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    return headers


def opencode_url(path: str, data: dict[str, Any] | None = None) -> str:
    params: dict[str, str] = {}
    data = data or {}
    directory = str(data.get("directory") or CFG.opencode_directory or "").strip()
    workspace = str(data.get("workspace") or data.get("workspace_id") or data.get("workspaceID") or "").strip()
    if directory:
        params["directory"] = directory
    if workspace:
        params["workspace"] = workspace
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    return f"{CFG.opencode_base_url}/{path.lstrip('/')}{query}"


def parse_json_bytes(raw: bytes) -> Any:
    if not raw:
        return {}
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


def opencode_json(
    method: str,
    path: str,
    data: dict[str, Any] | None = None,
    route_data: dict[str, Any] | None = None,
) -> Any:
    headers = opencode_headers()
    body = None
    if data is not None:
        body = json_bytes(data)
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(opencode_url(path, route_data or data), data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=max(1, CFG.opencode_timeout)) as resp:
            return parse_json_bytes(resp.read())
    except urllib.error.HTTPError as exc:
        raise OpenCodeUpstreamError(exc.code, parse_json_bytes(exc.read())) from exc


def normalize_model_ref(value: Any, id_key: str) -> tuple[dict[str, str] | None, str | None]:
    if value is None or value == "":
        return None, None
    if isinstance(value, str):
        provider, sep, model = value.partition("/")
        if not sep or not provider or not model:
            raise ValueError("model string must use provider/model")
        return {"providerID": provider, id_key: model}, None
    if not isinstance(value, dict):
        raise ValueError("model must be a provider/model string or object")
    provider = value.get("providerID") or value.get("provider")
    model = value.get("modelID") or value.get("id") or value.get("model")
    if not provider or not model:
        raise ValueError("model object must include providerID/provider and modelID/id")
    out = {"providerID": str(provider), id_key: str(model)}
    return out, str(value["variant"]) if value.get("variant") else None


def normalize_prompt_parts(data: dict[str, Any]) -> list[dict[str, Any]]:
    parts = data.get("parts")
    if parts is not None:
        if not isinstance(parts, list) or not parts:
            raise ValueError("parts must be a non-empty array")
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                raise ValueError("parts must contain objects with a type")
        return parts
    prompt = data.get("prompt", data.get("message"))
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("missing prompt; pass prompt as a string or parts as an array")
    return [{"type": "text", "text": prompt}]


def opencode_session_id(value: Any) -> str:
    if isinstance(value, dict):
        data = value.get("data") if isinstance(value.get("data"), dict) else value
        session_id = data.get("id")
        if isinstance(session_id, str) and session_id:
            return session_id
    raise ValueError("opencode session create response did not include an id")


def build_opencode_session_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key in ("title", "agent", "metadata", "permission"):
        if key in data:
            payload[key] = data[key]
    model, variant = normalize_model_ref(data.get("model"), "id")
    if model:
        if variant:
            model["variant"] = variant
        payload["model"] = model
    workspace = data.get("workspace") or data.get("workspace_id") or data.get("workspaceID")
    if workspace:
        payload["workspaceID"] = workspace
    return payload


def build_opencode_prompt_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"parts": normalize_prompt_parts(data)}
    model, model_variant = normalize_model_ref(data.get("model"), "modelID")
    if model:
        payload["model"] = model
    optional_keys = {
        "agent": "agent",
        "messageID": "messageID",
        "message_id": "messageID",
        "noReply": "noReply",
        "no_reply": "noReply",
        "tools": "tools",
        "format": "format",
        "system": "system",
        "variant": "variant",
    }
    for source, target in optional_keys.items():
        if source in data:
            payload[target] = data[source]
    if model_variant and "variant" not in payload:
        payload["variant"] = model_variant
    return payload


def call_opencode_prompt(data: dict[str, Any]) -> dict[str, Any]:
    session_id = str(data.get("session_id") or data.get("sessionID") or "").strip()
    created_session = False
    if not session_id:
        session_id = opencode_session_id(opencode_json("POST", "/session", build_opencode_session_payload(data), data))
        created_session = True
    message = opencode_json(
        "POST",
        f"/session/{urllib.parse.quote(session_id, safe='')}/message",
        build_opencode_prompt_payload(data),
        data,
    )
    return {
        "status": "succeeded",
        "runtime": "opencode-api",
        "opencode": {
            **opencode_config_status(),
            "session_id": session_id,
            "created_session": created_session,
        },
        "message": message.get("data") if isinstance(message, dict) and "data" in message else message,
    }


def bearer_auth(handler: BaseHTTPRequestHandler) -> tuple[sqlite3.Row, sqlite3.Row]:
    auth = handler.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise PermissionError("missing bearer token")
    raw_token = auth.removeprefix("Bearer ").strip()
    with connect() as con:
        token = con.execute(
            "select * from api_tokens where token_hash=? and revoked_at is null",
            (sha256_hex(raw_token),),
        ).fetchone()
        if not token:
            raise PermissionError("invalid bearer token")
        user = con.execute("select * from users where id=?", (token["user_id"],)).fetchone()
        if not user:
            raise PermissionError("token has no user")
        return user, token


NETWORK_PRESETS = {
    "none": [],
    "default-deny": [],
    "openai": ["api.openai.com:443"],
    "github": ["github.com:443", "api.github.com:443"],
    "all": ["*", "udp://*"],
    "*": ["*", "udp://*"],
}


def list_of_strings(value: Any, name: str, max_items: int = 64) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = value
    else:
        raise ValueError(f"{name} must be a string or list of strings")
    out: list[str] = []
    for item in items[:max_items]:
        if not isinstance(item, str):
            raise ValueError(f"{name} must contain only strings")
        item = item.strip()
        if item:
            out.append(item)
    return out


def safe_rel_path(value: str) -> Path:
    rel = Path(value)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"unsafe file path: {value}")
    if not str(rel):
        raise ValueError("empty file path")
    return rel


def normalize_command(data: dict[str, Any]) -> list[str]:
    command = data.get("argv", data.get("command"))
    if isinstance(command, list):
        argv = []
        for item in command:
            if not isinstance(item, str) or not item:
                raise ValueError("command/argv list must contain non-empty strings")
            argv.append(item)
        if not argv:
            raise ValueError("command/argv cannot be empty")
        return argv
    if isinstance(command, str) and command.strip():
        return ["/bin/sh", "-c", command]
    raise ValueError("missing command; pass command as a string or argv as a list")


def bounded_timeout(data: dict[str, Any]) -> int:
    raw = data.get("timeout", CFG.sandbox_timeout)
    try:
        timeout = int(raw)
    except (TypeError, ValueError):
        raise ValueError("timeout must be an integer number of seconds")
    return max(1, min(timeout, CFG.sandbox_max_timeout))


def decode_limited(raw: bytes) -> tuple[str, bool]:
    limit = max(1024, CFG.sandbox_output_limit)
    truncated = len(raw) > limit
    chunk = raw[:limit]
    text = chunk.decode("utf-8", errors="replace")
    return text, truncated


def write_request_files(run_dir: Path, data: dict[str, Any]) -> None:
    files = data.get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("files must be an object of relative path to content")
    for rel_name, payload in files.items():
        if not isinstance(rel_name, str):
            raise ValueError("files keys must be paths")
        rel = safe_rel_path(rel_name)
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, str):
            target.write_text(payload, encoding="utf-8")
        elif isinstance(payload, dict):
            content = payload.get("content", "")
            encoding = payload.get("encoding", "utf-8")
            if not isinstance(content, str):
                raise ValueError(f"files[{rel_name}].content must be a string")
            if encoding == "base64":
                target.write_bytes(base64.b64decode(content))
            elif encoding == "utf-8":
                target.write_text(content, encoding="utf-8")
            else:
                raise ValueError(f"unsupported file encoding for {rel_name}: {encoding}")
        else:
            raise ValueError(f"files[{rel_name}] must be a string or object")


def default_readable_paths(extra: list[str]) -> list[str]:
    paths = []
    seen = set()
    for path in CFG.sandbox_default_readable + extra:
        if path and path not in seen and os.path.exists(path):
            seen.add(path)
            paths.append(path)
    return paths


def network_rules(data: dict[str, Any]) -> list[str]:
    explicit = list_of_strings(data.get("net_allow"), "net_allow")
    if explicit:
        return explicit
    network = str(data.get("network", "default-deny")).strip().lower()
    return list(NETWORK_PRESETS.get(network, []))


def build_sandlock_args(data: dict[str, Any], run_id: str, run_dir: Path, sandlock_bin: str) -> tuple[list[str], int]:
    argv = normalize_command(data)
    timeout = bounded_timeout(data)
    fs_readable = default_readable_paths(list_of_strings(data.get("fs_readable"), "fs_readable"))
    fs_writable = [str(run_dir)] + list_of_strings(data.get("fs_writable"), "fs_writable")
    max_memory = str(data.get("max_memory") or CFG.sandbox_max_memory)
    max_processes = int(data.get("max_processes") or CFG.sandbox_max_processes)

    args = [sandlock_bin, "run", "--name", run_id, "-t", str(timeout)]
    if max_memory:
        args += ["-m", max_memory]
    if max_processes > 0:
        args += ["-P", str(max_processes)]
    for protection in CFG.sandbox_allow_degraded:
        args += ["--allow-degraded", protection]
    for path in fs_readable:
        args += ["-r", path]
    for path in fs_writable:
        args += ["-w", path]
    args += ["--workdir", str(run_dir)]

    if data.get("clean_env", True):
        args.append("--clean-env")
    env_vars = data.get("env") or {}
    if not isinstance(env_vars, dict):
        raise ValueError("env must be an object")
    for key, val in env_vars.items():
        if not isinstance(key, str) or not key or "=" in key:
            raise ValueError("env keys must be non-empty strings without '='")
        args += ["--env", f"{key}={str(val)}"]

    image = data.get("image")
    if isinstance(image, str) and image.strip():
        args += ["--image", image.strip()]

    for spec in network_rules(data):
        args += ["--net-allow", spec]
    for spec in list_of_strings(data.get("net_deny"), "net_deny"):
        args += ["--net-deny", spec]
    for rule in list_of_strings(data.get("http_allow"), "http_allow"):
        args += ["--http-allow", rule]
    for rule in list_of_strings(data.get("http_deny"), "http_deny"):
        args += ["--http-deny", rule]
    for ca_path in list_of_strings(data.get("http_inject_ca"), "http_inject_ca"):
        args += ["--http-inject-ca", ca_path]

    args += ["--", *argv]
    return args, timeout


def run_sandlock_executor(data: dict[str, Any], run_id: str) -> dict[str, Any]:
    sandlock_bin = sandlock_executable()
    if not sandlock_bin:
        return {
            "status": "executor_unavailable",
            "runtime": "sandlock-riscv-cli",
            "error": "sandlock binary not found; set ZETTAI_SANDLOCK_BIN or install sandlock in PATH",
            "executor": executor_status(),
        }

    CFG.sandbox_root.mkdir(parents=True, exist_ok=True)
    run_dir = (CFG.sandbox_root / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    write_request_files(run_dir, data)
    args, timeout = build_sandlock_args(data, run_id, run_dir, sandlock_bin)
    start = time.monotonic()
    try:
        proc = subprocess.run(
            args,
            cwd=run_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout + 5,
            check=False,
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        stdout, stdout_truncated = decode_limited(proc.stdout)
        stderr, stderr_truncated = decode_limited(proc.stderr)
        return {
            "status": "succeeded" if proc.returncode == 0 else "failed",
            "runtime": "sandlock-riscv-cli",
            "exit_code": proc.returncode,
            "duration_ms": duration_ms,
            "stdout": stdout,
            "stderr": stderr,
            "stdout_truncated": stdout_truncated,
            "stderr_truncated": stderr_truncated,
            "workdir": str(run_dir),
            "argv": normalize_command(data),
            "executor": {"sandlock_bin": sandlock_bin},
        }
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        stdout, stdout_truncated = decode_limited(exc.stdout or b"")
        stderr, stderr_truncated = decode_limited(exc.stderr or b"")
        return {
            "status": "timed_out",
            "runtime": "sandlock-riscv-cli",
            "exit_code": None,
            "duration_ms": duration_ms,
            "stdout": stdout,
            "stderr": stderr,
            "stdout_truncated": stdout_truncated,
            "stderr_truncated": stderr_truncated,
            "workdir": str(run_dir),
            "argv": normalize_command(data),
            "executor": {"sandlock_bin": sandlock_bin},
        }


def charge_usage(user_id: int, api_token_id: int, endpoint: str, charge: int, request_snapshot: str, allow_negative: bool = False) -> int:
    with connect() as con:
        con.execute("begin immediate")
        fresh = con.execute("select token_balance from users where id=?", (user_id,)).fetchone()
        if fresh["token_balance"] < charge and not allow_negative:
            con.execute("rollback")
            raise PermissionError("insufficient token balance")
        con.execute("update users set token_balance=token_balance-? where id=?", (charge, user_id))
        con.execute(
            """
            insert into usage_events(user_id, api_token_id, endpoint, tokens_used, request_json, created_at)
            values(?, ?, ?, ?, ?, ?)
            """,
            (user_id, api_token_id, endpoint, charge, request_snapshot, now()),
        )
        remaining = con.execute("select token_balance from users where id=?", (user_id,)).fetchone()["token_balance"]
        con.execute("commit")
        return int(remaining)


# --- AWS Marketplace integration -------------------------------------------
# ResolveCustomer / GetEntitlements are JSON-RPC over HTTPS with SigV4 auth.
# Implemented with the stdlib so the deployment stays dependency-free.


def aws_configured() -> bool:
    return bool(CFG.aws_access_key and CFG.aws_secret_key)


def _sigv4_request(host: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = json_bytes(payload)
    amz_date = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    date_stamp = amz_date[:8]
    service = "aws-marketplace"
    canonical_headers = (
        f"content-type:application/x-amz-json-1.1\nhost:{host}\n"
        f"x-amz-date:{amz_date}\nx-amz-target:{target}\n"
    )
    signed_headers = "content-type;host;x-amz-date;x-amz-target"
    canonical_request = "\n".join(
        ["POST", "/", "", canonical_headers, signed_headers, hashlib.sha256(body).hexdigest()]
    )
    scope = f"{date_stamp}/{CFG.aws_region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
    )

    def hmac_sha(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    key = hmac_sha(("AWS4" + CFG.aws_secret_key).encode("utf-8"), date_stamp)
    key = hmac_sha(key, CFG.aws_region)
    key = hmac_sha(key, service)
    key = hmac_sha(key, "aws4_request")
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    req = urllib.request.Request(
        f"https://{host}/",
        data=body,
        headers={
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Date": amz_date,
            "X-Amz-Target": target,
            "Authorization": (
                f"AWS4-HMAC-SHA256 Credential={CFG.aws_access_key}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            ),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:512]
        raise RuntimeError(f"AWS {target} failed: HTTP {exc.code} {detail}") from exc


def aws_resolve_customer(registration_token: str) -> dict[str, Any]:
    return _sigv4_request(
        f"metering.marketplace.{CFG.aws_region}.amazonaws.com",
        "AWSMPMeteringService.ResolveCustomer",
        {"RegistrationToken": registration_token},
    )


def aws_entitlement_filter(customer_reference: str) -> dict[str, list[str]]:
    """Select the current AWS Marketplace entitlement identity field.

    New SaaS integrations identify an agreement by LicenseArn (preferred) or
    CustomerAWSAccountId. CustomerIdentifier remains supported for existing
    integrations.
    """
    if customer_reference.startswith("arn:"):
        key = "LICENSE_ARN"
    elif customer_reference.isdigit():
        key = "CUSTOMER_AWS_ACCOUNT_ID"
    else:
        key = "CUSTOMER_IDENTIFIER"
    return {key: [customer_reference]}


def aws_get_entitlements(customer_identifier: str, product_code: str) -> list[dict[str, Any]]:
    entitlements: list[dict[str, Any]] = []
    next_token = None
    while True:
        payload: dict[str, Any] = {
            "ProductCode": product_code,
            "Filter": aws_entitlement_filter(customer_identifier),
        }
        if next_token:
            payload["NextToken"] = next_token
        resp = _sigv4_request(
            f"entitlement.marketplace.{CFG.aws_region}.amazonaws.com",
            "AWSMPEntitlementService.GetEntitlements",
            payload,
        )
        entitlements.extend(resp.get("Entitlements") or [])
        next_token = resp.get("NextToken")
        if not next_token:
            return entitlements


def entitlement_units(entitlements: list[dict[str, Any]]) -> int:
    total = 0
    for ent in entitlements:
        value = ent.get("Value") or {}
        total += int(value.get("IntegerValue") or 0)
    return total


def upsert_aws_subscription(
    customer_identifier: str,
    product_code: str,
    aws_account_id: str = "",
    user_id: int | None = None,
    status: str | None = None,
    entitlements_json: str | None = None,
) -> sqlite3.Row:
    with connect() as con:
        row = con.execute(
            "select * from aws_subscriptions where customer_identifier=?",
            (customer_identifier,),
        ).fetchone()
        if row:
            con.execute(
                """
                update aws_subscriptions set
                    aws_account_id=coalesce(nullif(?, ''), aws_account_id),
                    product_code=coalesce(nullif(?, ''), product_code),
                    user_id=coalesce(?, user_id),
                    status=coalesce(?, status),
                    entitlements_json=coalesce(?, entitlements_json),
                    updated_at=?
                where customer_identifier=?
                """,
                (aws_account_id, product_code, user_id, status, entitlements_json, now(), customer_identifier),
            )
        else:
            con.execute(
                """
                insert into aws_subscriptions(
                    customer_identifier, aws_account_id, product_code, user_id,
                    status, entitlements_json, created_at, updated_at)
                values(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_identifier,
                    aws_account_id,
                    product_code,
                    user_id,
                    status or "pending",
                    entitlements_json or "[]",
                    now(),
                    now(),
                ),
            )
        return con.execute(
            "select * from aws_subscriptions where customer_identifier=?",
            (customer_identifier,),
        ).fetchone()


def revoke_user_tokens(user_id: int) -> int:
    with connect() as con:
        cur = con.execute(
            "update api_tokens set revoked_at=? where user_id=? and revoked_at is null",
            (now(), user_id),
        )
        return cur.rowcount


def grant_marketplace_tokens(user_id: int, units: int, reference: str) -> None:
    if CFG.aws_entitlement_grant <= 0 or units <= 0:
        return
    tokens = units * CFG.aws_entitlement_grant
    with connect() as con:
        already = con.execute(
            "select 1 from purchases where user_id=? and provider='aws-marketplace' and external_id=?",
            (user_id, reference),
        ).fetchone()
        if already:
            return
        con.execute("update users set token_balance=token_balance+? where id=?", (tokens, user_id))
        con.execute(
            "insert into purchases(user_id, provider, external_id, tokens, created_at) values(?, ?, ?, ?, ?)",
            (user_id, "aws-marketplace", reference, tokens, now()),
        )


def refresh_aws_entitlements(customer_identifier: str) -> sqlite3.Row | None:
    with connect() as con:
        sub = con.execute(
            "select * from aws_subscriptions where customer_identifier=?",
            (customer_identifier,),
        ).fetchone()
    if not sub:
        return None
    product_code = sub["product_code"] or CFG.aws_product_code
    if not (aws_configured() and product_code):
        return sub
    entitlements = aws_get_entitlements(customer_identifier, product_code)
    active = [ent for ent in entitlements if int((ent.get("Value") or {}).get("IntegerValue") or 0) > 0]
    status = "active" if active else "inactive"
    sub = upsert_aws_subscription(
        customer_identifier,
        product_code,
        status=status,
        entitlements_json=json.dumps(entitlements, separators=(",", ":"))[:65536],
    )
    if sub["user_id"]:
        if status == "active":
            newest = max((str(ent.get("ExpirationDate") or "")) for ent in active) if active else ""
            grant_marketplace_tokens(int(sub["user_id"]), entitlement_units(active), f"{customer_identifier}:{newest}")
        else:
            revoke_user_tokens(int(sub["user_id"]))
    return sub


class Handler(BaseHTTPRequestHandler):
    server_version = "ZettaiAgentAPI/0.1"
    # HTTP/1.1 so streamed (chunked) LLM proxy responses are legal; every
    # non-chunked path already sets Content-Length.
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.getenv("ZETTAI_VERBOSE", "0") == "1":
            super().log_message(fmt, *args)

    def end_headers(self) -> None:
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.end_headers()

    def send_json(self, code: int, value: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json_bytes(value)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for key, val in (extra_headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        self.wfile.write(raw)

    def redirect(self, url: str, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(302)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        for key, val in (extra_headers or {}).items():
            self.send_header(key, val)
        self.end_headers()

    def user_from_cookie(self) -> sqlite3.Row | None:
        raw_cookie = self.headers.get("Cookie", "")
        jar = cookies.SimpleCookie()
        jar.load(raw_cookie)
        morsel = jar.get(CFG.cookie_name)
        if not morsel:
            return None
        token_hash = sha256_hex(morsel.value)
        with connect() as con:
            sess = con.execute(
                "select * from sessions where token_hash=? and expires_at>?",
                (token_hash, now()),
            ).fetchone()
            if not sess:
                return None
            return con.execute("select * from users where id=?", (sess["user_id"],)).fetchone()

    def require_user(self) -> sqlite3.Row:
        user = self.user_from_cookie()
        if not user:
            raise PermissionError("login required")
        return user

    def session_cookie(self, token: str) -> str:
        parts = [
            f"{CFG.cookie_name}={token}",
            "Path=/",
            "Max-Age=2592000",
            "HttpOnly",
            "SameSite=Lax",
        ]
        if CFG.cookie_domain:
            parts.append(f"Domain={CFG.cookie_domain}")
        if CFG.public_url.startswith("https://"):
            parts.append("Secure")
        return "; ".join(parts)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/health":
                self.send_json(
                    200,
                    {
                        "ok": True,
                        "db": str(CFG.db_path),
                        "static_root": str(CFG.static_root),
                        "executor": executor_status(),
                        "opencode": opencode_config_status(),
                    },
                )
            elif path == "/api/me":
                self.handle_me()
            elif path == "/api/tokens":
                self.handle_list_tokens()
            elif path == "/api/opencode/status":
                self.handle_opencode_status()
            elif path == "/auth/github/start":
                self.handle_oauth_start("github")
            elif path == "/auth/google/start":
                self.handle_oauth_start("google")
            elif path == "/auth/github/callback":
                self.handle_github_callback(parsed)
            elif path == "/auth/google/callback":
                self.handle_google_callback(parsed)
            elif path == "/api/aws/status":
                self.handle_aws_status()
            elif path == "/v1/models":
                self.handle_llm_proxy(path)
            elif path == "/aws/fulfill":
                # Buyers who navigate here directly (not via the AWS POST
                # redirect) just land on the portal.
                self.redirect(CFG.frontend_url + "/?aws=direct")
            else:
                self.serve_static(path)
        except PermissionError as exc:
            self.send_json(401, {"error": str(exc)})
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/dev-login":
                self.handle_dev_login()
            elif path == "/api/tokens":
                self.handle_create_token()
            elif path == "/api/tokens/revoke":
                self.handle_revoke_token()
            elif path == "/api/tokens/rotate":
                self.handle_rotate_token()
            elif path == "/api/checkout":
                self.handle_checkout()
            elif path == "/v1/agent/run":
                self.handle_agent_run()
            elif path in ("/v1/chat/completions", "/v1/completions", "/v1/embeddings"):
                self.handle_llm_proxy(path)
            elif path == "/aws/fulfill":
                self.handle_aws_fulfill()
            elif path == "/api/aws/link":
                self.handle_aws_link()
            elif path.startswith("/aws/sns/"):
                self.handle_aws_sns(path)
            elif path == "/v1/opencode/prompt":
                self.handle_opencode_prompt()
            else:
                self.send_json(404, {"error": "not found"})
        except PermissionError as exc:
            self.send_json(401, {"error": str(exc)})
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": str(exc)})

    def handle_me(self) -> None:
        user = self.require_user()
        with connect() as con:
            usage = con.execute(
                "select coalesce(sum(tokens_used), 0) as total_tokens_used from usage_events where user_id=?",
                (user["id"],),
            ).fetchone()
        self.send_json(
            200,
            {
                "user": {
                    "id": user["id"],
                    "provider": user["provider"],
                    "external_id": user["external_id"],
                    "email": user["email"],
                    "name": user["name"],
                    "token_balance": user["token_balance"],
                },
                "usage": {"total_tokens_used": usage["total_tokens_used"]},
            },
        )

    def handle_dev_login(self) -> None:
        if not CFG.dev_login:
            raise PermissionError("dev login disabled")
        data = request_json(self)
        if CFG.dev_login_secret and not hmac.compare_digest(
            str(data.get("secret") or ""), CFG.dev_login_secret
        ):
            raise PermissionError("dev login secret mismatch")
        email = str(data.get("email") or "founder@zett.ai")
        name = str(data.get("name") or "Zettai Founder")
        user = upsert_user("dev", email, email, name)
        token = create_session(user["id"])
        self.send_json(200, {"ok": True, "user_id": user["id"]}, {"Set-Cookie": self.session_cookie(token)})

    def handle_list_tokens(self) -> None:
        user = self.require_user()
        with connect() as con:
            rows = con.execute(
                "select id, prefix, name, created_at, revoked_at from api_tokens where user_id=? order by id desc",
                (user["id"],),
            ).fetchall()
        self.send_json(200, {"tokens": [dict(row) for row in rows]})

    def handle_create_token(self) -> None:
        user = self.require_user()
        data = request_json(self)
        name = str(data.get("name") or "default")[:80]
        raw = "ztai_" + secrets.token_urlsafe(32)
        prefix = raw[:14]
        with connect() as con:
            con.execute(
                "insert into api_tokens(token_hash, prefix, user_id, name, created_at) values(?, ?, ?, ?, ?)",
                (sha256_hex(raw), prefix, user["id"], name, now()),
            )
        self.send_json(201, {"token": raw, "prefix": prefix, "name": name})

    def _owned_token(self, con: sqlite3.Connection, user_id: int, token_id: Any) -> sqlite3.Row:
        try:
            token_id = int(token_id)
        except (TypeError, ValueError):
            raise ValueError("id must be an integer")
        row = con.execute(
            "select * from api_tokens where id=? and user_id=?",
            (token_id, user_id),
        ).fetchone()
        if not row:
            raise ValueError("unknown token id")
        return row

    def handle_revoke_token(self) -> None:
        user = self.require_user()
        data = request_json(self)
        with connect() as con:
            row = self._owned_token(con, user["id"], data.get("id"))
            if row["revoked_at"] is None:
                con.execute("update api_tokens set revoked_at=? where id=?", (now(), row["id"]))
        self.send_json(200, {"ok": True, "id": row["id"], "prefix": row["prefix"]})

    def handle_rotate_token(self) -> None:
        user = self.require_user()
        data = request_json(self)
        raw = "ztai_" + secrets.token_urlsafe(32)
        prefix = raw[:14]
        with connect() as con:
            row = self._owned_token(con, user["id"], data.get("id"))
            if row["revoked_at"] is None:
                con.execute("update api_tokens set revoked_at=? where id=?", (now(), row["id"]))
            con.execute(
                "insert into api_tokens(token_hash, prefix, user_id, name, created_at) values(?, ?, ?, ?, ?)",
                (sha256_hex(raw), prefix, user["id"], row["name"], now()),
            )
        self.send_json(201, {"token": raw, "prefix": prefix, "name": row["name"], "rotated_from": row["id"]})

    def handle_checkout(self) -> None:
        user = self.require_user()
        if CFG.stripe_secret_key and CFG.stripe_price_starter:
            payload = {
                "mode": "payment",
                "line_items[0][price]": CFG.stripe_price_starter,
                "line_items[0][quantity]": "1",
                "success_url": CFG.stripe_success_url,
                "cancel_url": CFG.stripe_cancel_url,
                "client_reference_id": str(user["id"]),
                "metadata[user_id]": str(user["id"]),
            }
            resp = http_json(
                "https://api.stripe.com/v1/checkout/sessions",
                payload,
                {"Authorization": f"Bearer {CFG.stripe_secret_key}"},
            )
            self.send_json(200, {"url": resp.get("url"), "id": resp.get("id")})
            return
        with connect() as con:
            con.execute(
                "update users set token_balance=token_balance+? where id=?",
                (CFG.dev_pack_tokens, user["id"]),
            )
            con.execute(
                "insert into purchases(user_id, provider, external_id, tokens, created_at) values(?, ?, ?, ?, ?)",
                (user["id"], "dev", "checkout-stub", CFG.dev_pack_tokens, now()),
            )
        self.send_json(
            200,
            {
                "message": f"Stripe is not configured; added {CFG.dev_pack_tokens} preview tokens.",
                "tokens_added": CFG.dev_pack_tokens,
            },
        )

    def handle_agent_run(self) -> None:
        data = request_json(self)
        user, token = bearer_auth(self)
        charge = max(1, CFG.run_token_cost)
        request_snapshot = json.dumps(data, separators=(",", ":"), ensure_ascii=False)[:8192]
        with connect() as con:
            fresh = con.execute("select token_balance from users where id=?", (user["id"],)).fetchone()
            if fresh["token_balance"] < charge:
                raise PermissionError("insufficient token balance")
        run_id = "run_" + secrets.token_hex(8)
        result = run_sandlock_executor(data, run_id)
        if result["status"] == "executor_unavailable":
            self.send_json(503, {"id": run_id, **result, "tokens_charged": 0})
            return
        remaining = charge_usage(user["id"], token["id"], "/v1/agent/run", charge, request_snapshot)
        self.send_json(
            200,
            {
                "id": run_id,
                "tokens_charged": charge,
                "token_balance": remaining,
                **result,
                "request": {
                    "image": data.get("image", ""),
                    "command": data.get("command", data.get("argv", "")),
                    "network": data.get("network", "default-deny"),
                },
            },
        )

    def handle_llm_proxy(self, path: str) -> None:
        """ZettAgent API: authenticated, metered proxy to the LLM upstream.

        Auth is a ztai_ bearer token; usage is charged after the response from
        the upstream usage object (falls back to a per-SSE-chunk estimate,
        then to run_token_cost). Streams SSE through with chunked encoding.
        """
        if not CFG.llm_upstream:
            self.send_json(503, {"error": "LLM upstream is not configured"})
            return
        user, token = bearer_auth(self)
        if self.command == "POST":
            with connect() as con:
                fresh = con.execute("select token_balance from users where id=?", (user["id"],)).fetchone()
            if fresh["token_balance"] <= 0:
                raise PermissionError("insufficient token balance; top up at " + CFG.frontend_url)
        body = request_body(self, 4 * 1024 * 1024) if self.command == "POST" else None
        headers = {
            "Content-Type": self.headers.get("Content-Type") or "application/json",
            "Accept": self.headers.get("Accept") or "*/*",
        }
        if CFG.llm_upstream_key:
            headers["Authorization"] = f"Bearer {CFG.llm_upstream_key}"
        req = urllib.request.Request(CFG.llm_upstream + path, data=body, headers=headers, method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=CFG.llm_timeout)
        except urllib.error.HTTPError as exc:
            raw = exc.read()[:65536]
            self.send_response(exc.code)
            self.send_header("Content-Type", exc.headers.get("Content-Type") or "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        except (urllib.error.URLError, OSError):
            self.send_json(502, {"error": "LLM upstream unavailable"})
            return

        collected = bytearray()
        with resp:
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.headers.get("Content-Type") or "application/json")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                while True:
                    chunk = resp.read(16384)
                    if not chunk:
                        break
                    collected += chunk
                    self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # client hung up; still charge for what upstream produced

        if self.command != "POST":
            return
        model_tokens = self._llm_usage_tokens(bytes(collected))
        if model_tokens > 0:
            charge = model_tokens * max(1, CFG.llm_token_rate)
        else:
            charge = max(1, CFG.run_token_cost)
        snapshot = json.dumps({"path": path, "bytes_in": len(body or b""), "bytes_out": len(collected), "model_tokens": model_tokens})
        charge_usage(user["id"], token["id"], path, charge, snapshot, allow_negative=True)

    @staticmethod
    def _llm_usage_tokens(raw: bytes) -> int:
        """Pull usage.total_tokens out of a JSON or SSE response body."""
        text = raw.decode("utf-8", errors="replace")
        candidates: list[str] = []
        if text.lstrip().startswith("{"):
            candidates.append(text)
        sse_events = 0
        for line in text.splitlines():
            if line.startswith("data: ") and line != "data: [DONE]":
                sse_events += 1
                candidates.append(line[6:])
        for payload in reversed(candidates):
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue
            usage = data.get("usage") if isinstance(data, dict) else None
            if isinstance(usage, dict) and usage.get("total_tokens"):
                return int(usage["total_tokens"])
        # SSE stream without a usage object: each event carries ~1 token.
        return sse_events

    AWS_REG_COOKIE = "zettai_aws_reg"

    def handle_aws_fulfill(self) -> None:
        """AWS Marketplace fulfillment URL (Redirect-to-website flow).

        After a buyer subscribes, AWS POSTs a form with
        x-amzn-marketplace-token to this endpoint. We resolve it to a
        stable customer reference, stash a short-lived registration record,
        and send the buyer to the portal to sign in and link their account.
        """
        form = request_form(self)
        reg_token = form.get("x-amzn-marketplace-token", "")
        if not reg_token:
            raise ValueError("missing x-amzn-marketplace-token")
        if not aws_configured():
            self.send_json(503, {"error": "AWS Marketplace credentials are not configured"})
            return
        resolved = aws_resolve_customer(reg_token)
        customer_id = str(
            resolved.get("CustomerIdentifier")
            or resolved.get("LicenseArn")
            or resolved.get("CustomerAWSAccountId")
            or ""
        )
        product_code = str(resolved.get("ProductCode") or CFG.aws_product_code)
        aws_account_id = str(resolved.get("CustomerAWSAccountId") or "")
        if not customer_id:
            raise ValueError("ResolveCustomer returned no usable customer reference")
        if CFG.aws_product_code and product_code != CFG.aws_product_code:
            raise PermissionError("Marketplace product code mismatch")
        upsert_aws_subscription(customer_id, product_code, aws_account_id=aws_account_id)

        user = self.user_from_cookie()
        if user:
            self.link_aws_customer(user, customer_id, product_code, aws_account_id)
            self.redirect(CFG.frontend_url + "/?aws=linked")
            return

        reg_secret = secrets.token_urlsafe(24)
        with connect() as con:
            con.execute(
                """
                insert into aws_registrations(
                    secret_hash, customer_identifier, aws_account_id, product_code, created_at)
                values(?, ?, ?, ?, ?)
                """,
                (sha256_hex(reg_secret), customer_id, aws_account_id, product_code, now()),
            )
        cookie_parts = [
            f"{self.AWS_REG_COOKIE}={reg_secret}",
            "Path=/",
            "Max-Age=3600",
            "HttpOnly",
            "SameSite=Lax",
        ]
        if CFG.public_url.startswith("https://"):
            cookie_parts.append("Secure")
        self.redirect(CFG.frontend_url + "/?aws=pending", {"Set-Cookie": "; ".join(cookie_parts)})

    def link_aws_customer(self, user: sqlite3.Row, customer_id: str, product_code: str, aws_account_id: str) -> None:
        upsert_aws_subscription(
            customer_id, product_code, aws_account_id=aws_account_id, user_id=int(user["id"])
        )
        try:
            refresh_aws_entitlements(customer_id)
        except Exception:
            pass  # entitlement sync retries on the next SNS notification

    def handle_aws_link(self) -> None:
        user = self.require_user()
        raw_cookie = self.headers.get("Cookie", "")
        jar = cookies.SimpleCookie()
        jar.load(raw_cookie)
        morsel = jar.get(self.AWS_REG_COOKIE)
        if not morsel:
            raise ValueError("no pending AWS Marketplace registration")
        with connect() as con:
            reg = con.execute(
                "select * from aws_registrations where secret_hash=? and created_at>?",
                (sha256_hex(morsel.value), now() - 3600),
            ).fetchone()
            if not reg:
                raise ValueError("AWS Marketplace registration expired; subscribe again from AWS")
            con.execute("update aws_registrations set linked_user_id=? where id=?", (user["id"], reg["id"]))
        self.link_aws_customer(user, reg["customer_identifier"], reg["product_code"], reg["aws_account_id"])
        clear = f"{self.AWS_REG_COOKIE}=; Path=/; Max-Age=0"
        with connect() as con:
            sub = con.execute(
                "select * from aws_subscriptions where customer_identifier=?",
                (reg["customer_identifier"],),
            ).fetchone()
        self.send_json(
            200,
            {"ok": True, "customer_identifier": reg["customer_identifier"], "status": sub["status"] if sub else "pending"},
            {"Set-Cookie": clear},
        )

    def handle_aws_status(self) -> None:
        user = self.require_user()
        with connect() as con:
            rows = con.execute(
                "select customer_identifier, aws_account_id, product_code, status, entitlements_json, updated_at "
                "from aws_subscriptions where user_id=? order by updated_at desc",
                (user["id"],),
            ).fetchall()
        subs = []
        for row in rows:
            item = dict(row)
            try:
                item["entitlements"] = json.loads(item.pop("entitlements_json"))
            except json.JSONDecodeError:
                item["entitlements"] = []
            subs.append(item)
        self.send_json(200, {"subscriptions": subs})

    def handle_aws_sns(self, path: str) -> None:
        """SNS webhook for aws-mp-subscription/entitlement notifications.

        The unguessable path secret plus a TopicArn allowlist authenticates
        the caller (stdlib cannot verify SNS signatures). Always answers 200
        for recognized traffic so SNS does not retry forever.
        """
        secret = path.removeprefix("/aws/sns/").strip("/")
        if not (CFG.aws_sns_secret and hmac.compare_digest(secret, CFG.aws_sns_secret)):
            self.send_json(404, {"error": "not found"})
            return
        try:
            body = json.loads(request_body(self).decode("utf-8"))
        except json.JSONDecodeError:
            raise ValueError("invalid SNS body")
        topic_arn = str(body.get("TopicArn") or "")
        if CFG.aws_topic_arns and topic_arn not in CFG.aws_topic_arns:
            self.send_json(403, {"error": "unexpected TopicArn"})
            return
        msg_type = self.headers.get("x-amz-sns-message-type") or body.get("Type") or ""

        if msg_type == "SubscriptionConfirmation":
            subscribe_url = str(body.get("SubscribeURL") or "")
            parsed = urllib.parse.urlparse(subscribe_url)
            if parsed.scheme == "https" and parsed.hostname and parsed.hostname.endswith(".amazonaws.com"):
                with urllib.request.urlopen(subscribe_url, timeout=20) as resp:
                    resp.read()
                self.send_json(200, {"ok": True, "confirmed": topic_arn})
            else:
                self.send_json(400, {"error": "suspicious SubscribeURL"})
            return

        if msg_type == "Notification":
            try:
                msg = json.loads(str(body.get("Message") or "{}"))
            except json.JSONDecodeError:
                msg = {}
            action = str(msg.get("action") or "")
            customer_id = str(msg.get("customer-identifier") or "")
            product_code = str(msg.get("product-code") or CFG.aws_product_code)
            if customer_id:
                if action == "subscribe-success":
                    upsert_aws_subscription(customer_id, product_code, status="active")
                elif action == "subscribe-fail":
                    upsert_aws_subscription(customer_id, product_code, status="failed")
                elif action == "unsubscribe-pending":
                    upsert_aws_subscription(customer_id, product_code, status="unsubscribe-pending")
                elif action == "unsubscribe-success":
                    sub = upsert_aws_subscription(customer_id, product_code, status="unsubscribed")
                    if sub["user_id"]:
                        revoke_user_tokens(int(sub["user_id"]))
                elif action == "entitlement-updated":
                    upsert_aws_subscription(customer_id, product_code)
                    try:
                        refresh_aws_entitlements(customer_id)
                    except Exception:
                        pass
            self.send_json(200, {"ok": True, "action": action})
            return

        self.send_json(200, {"ok": True, "ignored": msg_type})

    def handle_opencode_status(self) -> None:
        status = opencode_config_status()
        try:
            opencode_json("GET", "/session/status")
            self.send_json(200, {**status, "available": True})
        except OpenCodeUpstreamError as exc:
            self.send_json(200, {**status, "available": False, "status": exc.status, "upstream": exc.payload})
        except (ConnectionError, TimeoutError, urllib.error.URLError) as exc:
            self.send_json(200, {**status, "available": False, "error": str(exc)})

    def handle_opencode_prompt(self) -> None:
        data = request_json(self)
        user, token = bearer_auth(self)
        charge = max(1, CFG.opencode_token_cost)
        request_snapshot = json.dumps(data, separators=(",", ":"), ensure_ascii=False)[:8192]
        with connect() as con:
            fresh = con.execute("select token_balance from users where id=?", (user["id"],)).fetchone()
            if fresh["token_balance"] < charge:
                raise PermissionError("insufficient token balance")
        run_id = "opc_" + secrets.token_hex(8)
        try:
            result = call_opencode_prompt(data)
        except OpenCodeUpstreamError as exc:
            self.send_json(
                502,
                {
                    "id": run_id,
                    "status": "upstream_error",
                    "runtime": "opencode-api",
                    "error": "opencode request failed",
                    "upstream_status": exc.status,
                    "upstream": exc.payload,
                    "opencode": opencode_config_status(),
                    "tokens_charged": 0,
                },
            )
            return
        except (ConnectionError, TimeoutError, urllib.error.URLError) as exc:
            self.send_json(
                503,
                {
                    "id": run_id,
                    "status": "opencode_unavailable",
                    "runtime": "opencode-api",
                    "error": str(exc),
                    "opencode": opencode_config_status(),
                    "tokens_charged": 0,
                },
            )
            return
        remaining = charge_usage(user["id"], token["id"], "/v1/opencode/prompt", charge, request_snapshot)
        self.send_json(
            200,
            {
                "id": run_id,
                "tokens_charged": charge,
                "token_balance": remaining,
                **result,
                "request": {
                    "session_id": data.get("session_id", data.get("sessionID", "")),
                    "agent": data.get("agent", ""),
                    "model": data.get("model", ""),
                },
            },
        )

    def handle_oauth_start(self, provider: str) -> None:
        if provider == "github":
            if not (CFG.github_client_id and CFG.github_client_secret):
                self.send_json(503, {"error": "GitHub OAuth is not configured"})
                return
            base = "https://github.com/login/oauth/authorize"
            params = {
                "client_id": CFG.github_client_id,
                "redirect_uri": CFG.callback_url("github"),
                "scope": "read:user user:email",
                "state": self.create_oauth_state(provider),
            }
        elif provider == "google":
            if not (CFG.google_client_id and CFG.google_client_secret):
                self.send_json(503, {"error": "Google OAuth is not configured"})
                return
            base = "https://accounts.google.com/o/oauth2/v2/auth"
            params = {
                "client_id": CFG.google_client_id,
                "redirect_uri": CFG.callback_url("google"),
                "response_type": "code",
                "scope": "openid email profile",
                "state": self.create_oauth_state(provider),
                "access_type": "online",
            }
        else:
            self.send_json(404, {"error": "unknown provider"})
            return
        self.redirect(base + "?" + urllib.parse.urlencode(params))

    def create_oauth_state(self, provider: str) -> str:
        state = secrets.token_urlsafe(24)
        with connect() as con:
            con.execute(
                "insert into oauth_states(state, provider, created_at) values(?, ?, ?)",
                (state, provider, now()),
            )
        return state

    def consume_oauth_state(self, provider: str, state: str) -> None:
        with connect() as con:
            row = con.execute("select * from oauth_states where state=? and provider=?", (state, provider)).fetchone()
            if not row or row["created_at"] < now() - 600:
                raise PermissionError("invalid OAuth state")
            con.execute("delete from oauth_states where state=?", (state,))

    def finish_login(self, provider: str, external_id: str, email: str, name: str) -> None:
        user = upsert_user(provider, external_id, email, name)
        token = create_session(user["id"])
        self.redirect(CFG.frontend_url, {"Set-Cookie": self.session_cookie(token)})

    def handle_github_callback(self, parsed: urllib.parse.ParseResult) -> None:
        query = urllib.parse.parse_qs(parsed.query)
        code = query.get("code", [""])[0]
        state = query.get("state", [""])[0]
        self.consume_oauth_state("github", state)
        token_resp = http_json(
            "https://github.com/login/oauth/access_token",
            {
                "client_id": CFG.github_client_id,
                "client_secret": CFG.github_client_secret,
                "code": code,
                "redirect_uri": CFG.callback_url("github"),
            },
        )
        access_token = token_resp.get("access_token")
        if not access_token:
            raise PermissionError("GitHub token exchange failed")
        headers = {"Authorization": f"Bearer {access_token}", "User-Agent": "zettai-agent-api"}
        profile = http_json("https://api.github.com/user", headers=headers)
        email = profile.get("email") or ""
        if not email:
            emails = http_json("https://api.github.com/user/emails", headers=headers)
            for item in emails if isinstance(emails, list) else []:
                if item.get("primary") and item.get("verified"):
                    email = item.get("email", "")
                    break
        self.finish_login("github", str(profile.get("id")), email or f"github-{profile.get('id')}@users.noreply.github.com", profile.get("name") or profile.get("login") or "")

    def handle_google_callback(self, parsed: urllib.parse.ParseResult) -> None:
        query = urllib.parse.parse_qs(parsed.query)
        code = query.get("code", [""])[0]
        state = query.get("state", [""])[0]
        self.consume_oauth_state("google", state)
        token_resp = http_json(
            "https://oauth2.googleapis.com/token",
            {
                "client_id": CFG.google_client_id,
                "client_secret": CFG.google_client_secret,
                "code": code,
                "redirect_uri": CFG.callback_url("google"),
                "grant_type": "authorization_code",
            },
        )
        access_token = token_resp.get("access_token")
        if not access_token:
            raise PermissionError("Google token exchange failed")
        profile = http_json("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {access_token}"})
        self.finish_login("google", str(profile.get("sub")), profile.get("email") or "", profile.get("name") or "")

    def serve_static(self, url_path: str) -> None:
        rel = urllib.parse.unquote(url_path).lstrip("/")
        if not rel:
            rel = "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (CFG.static_root / rel).resolve()
        try:
            target.relative_to(CFG.static_root)
        except ValueError:
            self.send_json(403, {"error": "forbidden"})
            return
        if not target.exists() or not target.is_file():
            self.send_json(404, {"error": "not found"})
            return
        raw = target.read_bytes()
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix in {".html", ".js", ".css", ".svg"}:
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=env_int("PORT", 8787))
    args = parser.parse_args()
    global CFG
    CFG = Config(args.host, args.port)
    init_db()
    print(f"Zettai Agent API listening on http://{args.host}:{args.port}")
    print(f"static_root={CFG.static_root}")
    print(f"db={CFG.db_path}")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

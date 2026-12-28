"""Client for the Famulor Platform API v1."""

from __future__ import annotations

import base64
import binascii
import copy
import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from jsonschema import Draft202012Validator

DEFAULT_BASE_URL = "https://app.famulor.io/api/v1"
USER_AGENT = "pydantic-ai-famulor/0.1.0 (+https://github.com/Famulor-SI/pydantic-ai-famulor)"


class FamulorError(Exception):
    """Raised when a Famulor request fails."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(message)


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    """Load the bundled catalog generated from Famulor's public OpenAPI specification."""
    data: dict[str, Any] = json.loads(
        files(__package__ or "pydantic_ai_famulor").joinpath("catalog.json").read_text(encoding="utf-8")
    )
    return data


def normalize_host(value: str | None, suffix: str, default: str) -> str:
    """Validate an HTTPS host and return the URL with the required API suffix."""
    if value is None or not value.strip():
        return default
    parsed = urlsplit(value.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise ValueError("Famulor URL must be an https:// URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Famulor URL must not contain credentials, a query or a fragment")
    if parsed.port not in (None, 443):
        raise ValueError("Famulor URL must use the default HTTPS port")
    if host == "app.famulor.de":
        raise ValueError("app.famulor.de is not supported")
    if parsed.path.rstrip("/") not in ("", suffix):
        raise ValueError(f"Famulor URL must be an HTTPS host or end with {suffix}")
    return f"https://{host}{suffix}"


@dataclass(frozen=True, repr=False)
class Secret:
    """An API key or webhook secret, given directly or read from an environment variable."""

    _value: str | None = field(default=None, repr=False)
    env_var: str | None = None

    @classmethod
    def from_env_var(cls, name: str) -> Secret:
        """Read the secret from environment variable `name` when it is first used."""
        return cls(env_var=name)

    def resolve_value(self) -> str | None:
        """Return the secret value, or `None` if it is not configured."""
        if self._value is not None:
            return self._value
        if self.env_var is not None:
            return os.environ.get(self.env_var)
        return None

    def __repr__(self) -> str:
        source = f"env_var={self.env_var!r}" if self.env_var else "value=***"
        return f"Secret({source})"


def as_secret(value: str | Secret | None, env_var: str) -> Secret:
    """Normalize a constructor argument into a `Secret` that falls back to `env_var`."""
    if value is None:
        return Secret.from_env_var(env_var)
    if isinstance(value, Secret):
        return value
    if isinstance(value, str):
        return Secret(value)
    raise TypeError("secret must be a string, a Secret or None")


def resolve_secret(secret: Secret, name: str) -> str:
    """Resolve a secret lazily and reject missing or malformed values."""
    value = secret.resolve_value()
    if not isinstance(value, str) or not value.strip():
        raise FamulorError(f"{name} is not configured")
    value = value.strip()
    if any(ch.isspace() for ch in value) or not value.isprintable():
        raise FamulorError(f"{name} contains invalid characters")
    return value


def validate(value: Any, schema: dict[str, Any], label: str) -> None:
    """Validate a value against a catalog schema without echoing the value in errors."""
    full = dict(schema)
    full["$defs"] = catalog()["$defs"]
    errors = sorted(Draft202012Validator(full).iter_errors(value), key=lambda e: str(list(e.path)))
    if errors:
        err = errors[0]
        location = ".".join(str(p) for p in err.path)
        where = f"{label}.{location}" if location else label
        raise ValueError(f"{where}: invalid value ({err.validator})")


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict,)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def dump(value: Any, max_chars: int = 30000) -> str:
    """Serialize a result for a language model, marking truncated output."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return text
    return json.dumps(
        {
            "truncated": True,
            "message": "Response truncated. Use filters or a smaller page size.",
            "preview": text[:max_chars],
        },
        ensure_ascii=False,
    )


class FamulorClient:
    """Execute any documented Famulor API v1 operation."""

    def __init__(
        self,
        api_key: str | Secret | None = None,
        base_url: str | None = None,
        *,
        allow_writes: bool = False,
        allowed_operations: list[str] | None = None,
        webhook_secret: str | Secret | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = as_secret(api_key, "FAMULOR_API_KEY")
        self.base_url = normalize_host(base_url, "/api/v1", DEFAULT_BASE_URL)
        self.allow_writes = allow_writes
        self.webhook_secret = (
            as_secret(webhook_secret, "FAMULOR_WEBHOOK_SECRET") if webhook_secret is not None else None
        )
        self.timeout = timeout
        self._transport = transport
        self._async_transport = async_transport
        ops = catalog()["operations"]
        if allowed_operations is not None:
            unknown = [name for name in allowed_operations if name not in ops]
            if unknown:
                raise ValueError("Unknown Famulor operations: " + ", ".join(unknown))
        self.allowed_operations = list(allowed_operations) if allowed_operations is not None else None

    def permitted(self, operation: str) -> bool:
        """Return whether an operation is enabled for this client."""
        op = catalog()["operations"].get(operation)
        if op is None:
            return False
        if self.allowed_operations is not None and operation not in self.allowed_operations:
            return False
        return op["method"] == "GET" or self.allow_writes

    def _prepare(
        self,
        operation: str,
        path: dict[str, Any] | None,
        query: dict[str, Any] | None,
        body: Any,
        headers: dict[str, Any] | None,
    ) -> tuple[str, str, dict[str, Any]]:
        ops = catalog()["operations"]
        if operation not in ops:
            raise ValueError(f"Unknown Famulor operation: {operation}")
        if not self.permitted(operation):
            raise FamulorError(f"Famulor operation {operation} is not enabled")
        op = ops[operation]
        supplied = {"path": dict(path or {}), "query": dict(query or {}), "header": dict(headers or {})}
        declared = {loc: {p["name"]: p for p in op["parameters"] if p["in"] == loc} for loc in supplied}
        for loc, values in supplied.items():
            unknown = set(values) - set(declared[loc])
            if unknown:
                raise ValueError(f"Unknown {loc} parameters for {operation}: {', '.join(sorted(unknown))}")
            for name, p in declared[loc].items():
                if name not in values or values[name] is None:
                    if p["required"]:
                        raise ValueError(f"{loc}.{name} is required for {operation}")
                    values.pop(name, None)
                    continue
                validate(values[name], p["schema"], f"{loc}.{name}")

        url_path = op["path"]
        for name, value in supplied["path"].items():
            text = str(value)
            if not text or text in (".", "..") or any(c in text for c in "/\\?#") or not text.isprintable():
                raise ValueError(f"path.{name} is not a valid identifier")
            url_path = url_path.replace("{" + name + "}", quote(text, safe=""))

        params: list[tuple[str, str]] = []
        for name, value in supplied["query"].items():
            if isinstance(value, list):
                if declared["query"][name].get("explode", True):
                    params.extend((name, _scalar(v)) for v in value)
                else:
                    params.append((name, ",".join(_scalar(v) for v in value)))
            else:
                params.append((name, _scalar(value)))

        key = resolve_secret(self.api_key, "FAMULOR_API_KEY")
        req_headers = {"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": USER_AGENT}
        for name, value in supplied["header"].items():
            req_headers[name] = str(value)

        kwargs: dict[str, Any] = {"headers": req_headers, "params": params}
        spec = op.get("body")
        if spec is None:
            if body is not None:
                raise ValueError(f"{operation} does not accept a request body")
            return op["method"], self.base_url + url_path, kwargs
        if body is None:
            if spec["required"]:
                raise ValueError(f"body is required for {operation}")
            return op["method"], self.base_url + url_path, kwargs

        body = copy.deepcopy(body)
        webhook_secret = ""
        if operation == "createWebhookSubscription":
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
            if "secret" in body:
                raise ValueError("Do not pass the webhook secret as a tool argument; configure webhook_secret")
            secret = self.webhook_secret or Secret.from_env_var("FAMULOR_WEBHOOK_SECRET")
            webhook_secret = resolve_secret(secret, "FAMULOR_WEBHOOK_SECRET")
            if not 16 <= len(webhook_secret) <= 256:
                raise ValueError("FAMULOR_WEBHOOK_SECRET must contain 16-256 characters")

        if spec["content_type"] == "multipart/form-data":
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
            fields: dict[str, str] = {}
            uploads: dict[str, tuple[str, bytes, str]] = {}
            schema = self.expand(spec["schema"])
            props = schema.get("properties", {})
            for name in schema.get("required", []):
                if name not in body:
                    raise ValueError(f"body.{name} is required for {operation}")
            for name, value in body.items():
                if name not in props:
                    raise ValueError(f"Unknown body field for {operation}: {name}")
                if props[name].get("format") == "binary":
                    if not isinstance(value, dict) or not isinstance(value.get("content_base64"), str):
                        raise ValueError(f"body.{name} must contain filename and content_base64")
                    try:
                        content = base64.b64decode(value["content_base64"], validate=True)
                    except (binascii.Error, ValueError):
                        raise ValueError(f"body.{name}.content_base64 is invalid") from None
                    uploads[name] = (
                        str(value.get("filename") or "upload"),
                        content,
                        str(value.get("content_type") or "application/octet-stream"),
                    )
                else:
                    validate(value, props[name], f"body.{name}")
                    fields[name] = _scalar(value)
            kwargs["data"] = fields
            kwargs["files"] = uploads
        else:
            validate(body, spec["schema"], "body")
            if operation == "createWebhookSubscription":
                body["secret"] = webhook_secret
            kwargs["json"] = body
        return op["method"], self.base_url + url_path, kwargs

    @staticmethod
    def expand(schema: dict[str, Any]) -> dict[str, Any]:
        """Resolve a top-level schema reference."""
        ref = schema.get("$ref")
        if ref:
            resolved: dict[str, Any] = catalog()["$defs"][ref.split("/")[-1]]
            return resolved
        return schema

    @staticmethod
    def _decode(method: str, operation: str, response: httpx.Response) -> Any:
        status = response.status_code
        if 300 <= status < 400:
            raise FamulorError(
                f"Famulor {operation} returned a redirect (HTTP {status}); redirects are refused", status
            )
        if status >= 400:
            detail = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    err = payload.get("error") or payload.get("message") or ""
                    if isinstance(err, dict):
                        detail = ": ".join(str(err[k]) for k in ("code", "message") if err.get(k))
                    else:
                        detail = str(err)
            except ValueError:
                detail = ""
            suffix = f": {detail[:500]}" if detail else ""
            uncertain = method != "GET" and status >= 500
            extra = " The write may have succeeded; check before retrying." if uncertain else ""
            raise FamulorError(f"Famulor {operation} failed with HTTP {status}{suffix}.{extra}", status)
        if not response.content:
            return {"data": None}
        ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype == "application/json" or ctype.endswith("+json"):
            try:
                return response.json()
            except ValueError:
                raise FamulorError(f"Famulor {operation} returned invalid JSON", status) from None
        return {
            "content_type": ctype,
            "size_bytes": len(response.content),
            "content_base64": base64.b64encode(response.content).decode("ascii"),
        }

    @staticmethod
    def _transport_error(method: str, operation: str, exc: httpx.HTTPError) -> FamulorError:
        extra = " The write may have succeeded; check before retrying." if method != "GET" else ""
        return FamulorError(f"Famulor {operation} request failed ({type(exc).__name__}).{extra}")

    def call(
        self,
        operation: str,
        path: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        body: Any = None,
        headers: dict[str, Any] | None = None,
    ) -> Any:
        """Call one operation synchronously."""
        method, url, kwargs = self._prepare(operation, path, query, body, headers)
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self._transport) as client:
                response = client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise self._transport_error(method, operation, exc) from None
        return self._decode(method, operation, response)

    async def call_async(
        self,
        operation: str,
        path: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        body: Any = None,
        headers: dict[str, Any] | None = None,
    ) -> Any:
        """Call one operation asynchronously."""
        method, url, kwargs = self._prepare(operation, path, query, body, headers)
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=False, transport=self._async_transport
            ) as client:
                response = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise self._transport_error(method, operation, exc) from None
        return self._decode(method, operation, response)


def snake(name: str) -> str:
    """Convert an operation ID to a snake_case tool name."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()

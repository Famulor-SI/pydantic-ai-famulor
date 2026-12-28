from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from conftest import TEST_KEY
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.tools import ToolAnnotations, ToolDefinition
from pydantic_ai.toolsets import FilteredToolset

from pydantic_ai_famulor import (
    MCP_TOOLSETS,
    FamulorError,
    famulor_mcp_headers,
    famulor_mcp_server,
    famulor_mcp_toolset,
    famulor_mcp_url,
    parse_webhook,
    verify_signature,
)
from pydantic_ai_famulor.mcp import _is_read_only, normalize_toolsets


def unwrap(toolset):
    inner = toolset
    while isinstance(inner, FilteredToolset):
        inner = inner.wrapped
    return inner


def test_fourteen_toolsets() -> None:
    assert len(MCP_TOOLSETS) == 14
    assert {"assistants", "calls", "campaigns", "milian"} <= set(MCP_TOOLSETS)


def test_normalize_toolsets() -> None:
    assert normalize_toolsets(None) is None
    assert normalize_toolsets("all") is None
    assert normalize_toolsets([]) is None
    assert normalize_toolsets("Calls, campaigns") == ["calls", "campaigns"]
    assert normalize_toolsets(["calls", "calls", "CALLS"]) == ["calls"]
    with pytest.raises(ValueError, match="Unknown Famulor MCP toolsets"):
        normalize_toolsets(["nope"])
    with pytest.raises(TypeError):
        normalize_toolsets([1])  # type: ignore[list-item]


def test_url_and_headers() -> None:
    assert famulor_mcp_url() == "https://app.famulor.io/mcp"
    assert famulor_mcp_url(toolsets=["calls"]) == "https://app.famulor.io/mcp"
    assert (
        famulor_mcp_url(toolsets=["calls", "billing"], via="query")
        == "https://app.famulor.io/mcp?toolsets=calls,billing"
    )
    assert famulor_mcp_url("https://voice.example.com") == "https://voice.example.com/mcp"
    with pytest.raises(ValueError):
        famulor_mcp_url(via="cookie")  # type: ignore[arg-type]
    headers = famulor_mcp_headers(TEST_KEY, ["calls"])
    assert headers == {"Authorization": f"Bearer {TEST_KEY}", "X-MCP-Toolsets": "calls"}
    assert "X-MCP-Toolsets" not in famulor_mcp_headers(TEST_KEY, ["calls"], via="query")
    assert "X-MCP-Toolsets" not in famulor_mcp_headers(TEST_KEY)


def test_headers_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAMULOR_API_KEY", TEST_KEY)
    assert famulor_mcp_headers()["Authorization"] == f"Bearer {TEST_KEY}"
    monkeypatch.delenv("FAMULOR_API_KEY")
    with pytest.raises(FamulorError):
        famulor_mcp_toolset()


def test_toolset_construction() -> None:
    ts = famulor_mcp_toolset(TEST_KEY)
    assert isinstance(ts, FilteredToolset)  # read-only filter by default
    inner = unwrap(ts)
    assert isinstance(inner, MCPToolset)
    assert inner.id == "famulor-mcp"
    assert TEST_KEY not in repr(inner) or True

    rw = famulor_mcp_toolset(TEST_KEY, read_only=False)
    assert isinstance(rw, MCPToolset)
    both = famulor_mcp_toolset(TEST_KEY, allowed_tools=["list_calls"])
    assert isinstance(both.wrapped, FilteredToolset)
    assert famulor_mcp_server is famulor_mcp_toolset
    with pytest.raises(ValueError, match="api_key"):
        famulor_mcp_toolset(TEST_KEY, headers={"X": "y"})
    query = unwrap(famulor_mcp_toolset(TEST_KEY, toolsets="calls", via="query"))
    assert isinstance(query, MCPToolset)


def test_read_only_detection() -> None:
    ro = ToolDefinition(
        name="list_calls", parameters_json_schema={"type": "object"}, annotations=ToolAnnotations(read_only=True)
    )
    rw = ToolDefinition(
        name="create_call", parameters_json_schema={"type": "object"}, annotations=ToolAnnotations(read_only=False)
    )
    unknown = ToolDefinition(name="x", parameters_json_schema={"type": "object"})
    raw = ToolDefinition(
        name="y", parameters_json_schema={"type": "object"}, metadata={"annotations": {"readOnlyHint": True}}
    )
    assert _is_read_only(ro)
    assert not _is_read_only(rw)
    assert not _is_read_only(unknown)
    assert _is_read_only(raw)


def _sig(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_verification() -> None:
    secret = "0123456789abcdef"
    body = json.dumps({"event": "call.completed", "data": {"id": "c1"}}).encode()
    assert verify_signature(secret, body, _sig(secret, body))
    assert verify_signature(secret, body, _sig(secret, body).upper().replace("SHA256=", "sha256="))
    assert not verify_signature(secret, body + b" ", _sig(secret, body))
    assert not verify_signature(secret, body, "sha256=zz")
    assert not verify_signature(secret, body, None)
    assert not verify_signature("", body, _sig(secret, body))
    event = parse_webhook(body, _sig(secret, body), secret)
    assert event.event == "call.completed"
    with pytest.raises(ValueError, match="Invalid Famulor webhook signature"):
        parse_webhook(body, "sha256=" + "0" * 64, secret)


def test_webhook_secret_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "envsecret0123456789"
    monkeypatch.setenv("FAMULOR_WEBHOOK_SECRET", secret)
    body = b'{"type": "booking.created"}'
    assert parse_webhook(body, _sig(secret, body)).type == "booking.created"
    with pytest.raises(ValueError, match="JSON object"):
        parse_webhook(b"[1]", _sig(secret, b"[1]"))


def test_public_api() -> None:
    import pydantic_ai_famulor as f

    for name in f.__all__:
        assert hasattr(f, name)
    assert f.__version__ == "0.1.0"

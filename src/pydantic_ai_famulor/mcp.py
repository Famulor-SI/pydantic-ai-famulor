"""Helpers for the hosted Famulor MCP server (https://app.famulor.io/mcp) in Pydantic AI."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal
from urllib.parse import quote

from pydantic_ai.mcp import MCPToolset
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import AbstractToolset

from .client import Secret, as_secret, normalize_host, resolve_secret

DEFAULT_MCP_URL = "https://app.famulor.io/mcp"
TOOLSETS_HEADER = "X-MCP-Toolsets"
TOOLSETS_QUERY_PARAM = "toolsets"

MCP_TOOLSETS: dict[str, str] = {
    "assistants": "Assistants, models, voices, tools, booking, integrations, and simulations",
    "calls": "Calls, history, live control, quality assurance, and callbacks",
    "campaigns": "Campaigns, audience leads, segments, consent, suppression, and outbound limits",
    "messaging": "WhatsApp, Messenger, messaging connectors, templates, and sender profiles",
    "telephony": "Phone numbers, SIP trunks, caller IDs, carrier connections, and verification",
    "knowledge": "Knowledge bases, FAQs, knowledge-gap inbox entries, documents, website crawl sources, and crawl runs",
    "dashboards": "Dashboards, analytics, reusable widgets, and layout",
    "automations": "Automations, CRM sync, and integration connections",
    "billing": "Balance, usage, transactions, invoices, and billing recovery",
    "settings": "Account, workspace settings, retention, domains, and sessions",
    "platform": "White-label platform administration: end-users, delegated tokens, credit transfers, custom payments",
    "migration": "Legacy account preview and migration",
    "tasks": "Durable long-running MCP tasks and their lifecycle",
    "milian": "Ask Milian for answers and analysis (uses additional workspace credits; needs explicit user approval)",
}

ToolsetSelection = Literal["header", "query"]


def normalize_toolsets(toolsets: str | Sequence[str] | None) -> list[str] | None:
    """Validate and normalize a toolset selection. `None` or `'all'` means every toolset."""
    if toolsets is None:
        return None
    names = [toolsets] if isinstance(toolsets, str) else list(toolsets)
    cleaned: list[str] = []
    for name in names:
        if not isinstance(name, str):
            raise TypeError("MCP toolset names must be strings")
        for part in name.split(","):
            part = part.strip().lower()
            if part and part not in cleaned:
                cleaned.append(part)
    if not cleaned or cleaned == ["all"]:
        return None
    unknown = [n for n in cleaned if n not in MCP_TOOLSETS]
    if unknown:
        raise ValueError("Unknown Famulor MCP toolsets: " + ", ".join(unknown) + ". Valid: " + ", ".join(MCP_TOOLSETS))
    return cleaned


def famulor_mcp_url(
    mcp_url: str | None = None,
    toolsets: str | Sequence[str] | None = None,
    *,
    via: ToolsetSelection = "header",
) -> str:
    """Return the MCP endpoint URL, adding `?toolsets=` when `via='query'`."""
    url = normalize_host(mcp_url, "/mcp", DEFAULT_MCP_URL)
    selected = normalize_toolsets(toolsets)
    if via not in ("header", "query"):
        raise ValueError("via must be 'header' or 'query'")
    if selected and via == "query":
        return f"{url}?{TOOLSETS_QUERY_PARAM}={quote(','.join(selected), safe=',')}"
    return url


def famulor_mcp_headers(
    api_key: str | Secret | None = None,
    toolsets: str | Sequence[str] | None = None,
    *,
    via: ToolsetSelection = "header",
) -> dict[str, str]:
    """Return the HTTP headers for the hosted MCP server (Bearer auth, optional `X-MCP-Toolsets`)."""
    key = resolve_secret(as_secret(api_key, "FAMULOR_API_KEY"), "FAMULOR_API_KEY")
    headers = {"Authorization": f"Bearer {key}"}
    selected = normalize_toolsets(toolsets)
    if selected and via == "header":
        headers[TOOLSETS_HEADER] = ",".join(selected)
    return headers


def _is_read_only(tool_def: ToolDefinition) -> bool:
    annotations = tool_def.annotations
    if annotations is not None and annotations.read_only is True:
        return True
    raw = (tool_def.metadata or {}).get("annotations")
    return isinstance(raw, dict) and raw.get("readOnlyHint") is True


def famulor_mcp_toolset(
    api_key: str | Secret | None = None,
    mcp_url: str | None = None,
    *,
    toolsets: str | Sequence[str] | None = None,
    via: ToolsetSelection = "header",
    read_only: bool = True,
    allowed_tools: Sequence[str] | None = None,
    id: str | None = "famulor-mcp",
    **kwargs: Any,
) -> AbstractToolset[Any]:
    """Connect a Pydantic AI agent to the hosted Famulor MCP server.

    The server exposes its tools over Streamable HTTP. Pydantic AI 2.x connects to it with
    [`MCPToolset`][pydantic_ai.mcp.MCPToolset] (the successor of `MCPServerStreamableHTTP`, which was
    removed in Pydantic AI v2).

    Args:
        api_key: Famulor API key (`fam_...`). Defaults to the `FAMULOR_API_KEY` environment variable.
        mcp_url: Optional white-label MCP host or its `/mcp` URL.
        toolsets: Restrict the server to selected tool groups, e.g. `["calls", "campaigns"]`.
            Sent as the `X-MCP-Toolsets` header (default) or the `?toolsets=` query parameter.
        via: How to send the toolset selection: `'header'` or `'query'`.
        read_only: Hide tools the server does not mark as read-only (`readOnlyHint`). Default `True`.
        allowed_tools: Optional allowlist of MCP tool names.
        id: Toolset ID, stable for durable execution.
        **kwargs: Extra arguments forwarded to `MCPToolset` (e.g. `init_timeout`, `max_retries`).
    """
    url = famulor_mcp_url(mcp_url, toolsets, via=via)
    headers = famulor_mcp_headers(api_key, toolsets, via=via)
    if "headers" in kwargs or "auth" in kwargs:
        raise ValueError("Pass the Famulor API key via api_key, not headers or auth")

    toolset: AbstractToolset[Any] = MCPToolset(url, headers=headers, id=id, **kwargs)
    if read_only:
        toolset = toolset.filtered(lambda _ctx, tool_def: _is_read_only(tool_def))
    if allowed_tools is not None:
        allowed = set(allowed_tools)
        toolset = toolset.filtered(lambda _ctx, tool_def: tool_def.name in allowed)
    return toolset


# Backwards-compatible alias for readers coming from Pydantic AI v1 docs.
famulor_mcp_server = famulor_mcp_toolset

__all__ = [
    "DEFAULT_MCP_URL",
    "MCP_TOOLSETS",
    "TOOLSETS_HEADER",
    "TOOLSETS_QUERY_PARAM",
    "famulor_mcp_headers",
    "famulor_mcp_server",
    "famulor_mcp_toolset",
    "famulor_mcp_url",
    "normalize_toolsets",
]

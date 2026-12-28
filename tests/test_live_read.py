"""Read-only live checks against the Famulor Platform API v1 and hosted MCP server.

Skipped unless FAMULOR_TEST_API_KEY is set. Only GET requests and MCP tools/list are used.
"""

from __future__ import annotations

import json
import os

import pytest

from pydantic_ai_famulor import MCP_TOOLSETS, FamulorClient, FamulorToolset, famulor_mcp_toolset

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("FAMULOR_TEST_API_KEY"), reason="FAMULOR_TEST_API_KEY not set"),
]


def _key() -> str:
    return os.environ["FAMULOR_TEST_API_KEY"].strip()


def test_live_rest_reads() -> None:
    client = FamulorClient(_key())
    for op in ["getMe", "getBalance", "listAssistants", "listCalls", "listCampaigns", "listPhoneNumbers"]:
        result = client.call(op, query={"limit": 2} if op.startswith("list") else None)
        assert result is not None
        print(f"{op}: ok ({type(result).__name__}, keys={sorted(result)[:6] if isinstance(result, dict) else '-'})")


async def test_live_toolset_read() -> None:
    ts = FamulorToolset(_key())
    out = json.loads(await ts.tools["famulor_list_assistants"].function(query={"limit": 2}))
    assert isinstance(out, dict)
    discovered = json.loads(ts.discover(search="campaign"))
    assert discovered["total"] > 0


async def _list(toolset) -> list:
    from pydantic_ai._run_context import RunContext
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.usage import RunUsage

    ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
    async with toolset:
        tools = await toolset.get_tools(ctx)
    return list(tools.values())


async def test_live_mcp_tool_listing() -> None:
    allt = await _list(famulor_mcp_toolset(_key(), read_only=False))
    names = [t.tool_def.name for t in allt]
    print(f"MCP tools (all): {len(names)}")
    assert len(names) > 500
    ro = await _list(famulor_mcp_toolset(_key()))
    print(f"MCP tools (read-only filter): {len(ro)}")
    assert 0 < len(ro) < len(allt)
    assert all(t.tool_def.annotations is not None and t.tool_def.annotations.read_only is True for t in ro)
    for via in ("header", "query"):
        calls = await _list(famulor_mcp_toolset(_key(), toolsets=["calls"], via=via, read_only=False))
        print(f"MCP tools (toolsets=calls via {via}): {len(calls)}")
        assert 0 < len(calls) < len(allt)
    assert len(MCP_TOOLSETS) == 14

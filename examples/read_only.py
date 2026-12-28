"""Read-only example: list Famulor tools and call read endpoints without an LLM."""

from __future__ import annotations

import asyncio
import json

from pydantic_ai_famulor import FamulorToolset, famulor_mcp_toolset


async def main() -> None:
    toolset = FamulorToolset()
    print("API v1 tools:", toolset.tool_names)
    print(json.loads(toolset.discover(search="calls", limit=5)))
    print(await toolset.tools["famulor_list_assistants"].function(query={"limit": 3}))

    mcp = famulor_mcp_toolset(toolsets=["calls"])
    print("MCP toolset:", type(mcp).__name__)


if __name__ == "__main__":
    asyncio.run(main())

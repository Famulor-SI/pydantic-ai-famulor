"""Minimal Pydantic AI agent with Famulor API v1 and MCP tools (needs a model provider key)."""

from pydantic_ai import Agent

from pydantic_ai_famulor import FamulorToolset, famulor_mcp_toolset

agent = Agent(
    "openai:gpt-5",
    toolsets=[
        FamulorToolset(),
        famulor_mcp_toolset(toolsets=["calls", "campaigns"]).prefixed("mcp"),
    ],
)

if __name__ == "__main__":
    print(agent.run_sync("How many calls did we have, and which campaigns are active?").output)

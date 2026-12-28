<img src="assets/famulor-fav.png" alt="Famulor" width="64">

# pydantic-ai-famulor

Use [Famulor](https://www.famulor.io) voice and messaging agents from [Pydantic AI](https://ai.pydantic.dev).

**AgentOS: One AI agent. Every channel.**

The package gives a Pydantic AI agent:

- `FamulorToolset`, a [`FunctionToolset`](https://ai.pydantic.dev/toolsets/#function-toolset) covering all 693 operations documented in the [Famulor Platform API v1](https://docs.famulor.io) (`https://app.famulor.io/api/v1`, Bearer `fam_...`).
- `famulor_mcp_toolset()`, a helper that connects to the hosted Famulor MCP server (`https://app.famulor.io/mcp`) through Pydantic AI's [`MCPToolset`](https://ai.pydantic.dev/mcp/client/), with support for the `X-MCP-Toolsets` header and the `?toolsets=` query parameter (14 toolsets).
- `parse_webhook()`, which verifies signed Famulor webhook deliveries (`X-Famulor-Signature: sha256=<hex>`).

Source and other Famulor integrations: [github.com/Famulor-SI](https://github.com/Famulor-SI).

## Installation

```bash
pip install git+https://github.com/Famulor-SI/pydantic-ai-famulor.git
export FAMULOR_API_KEY=fam_...
```

Requires Python 3.11 or newer and Pydantic AI 2.79 or newer. In Pydantic AI v2, `MCPToolset` replaces `MCPServerStreamableHTTP` and selects the Streamable HTTP transport from the server URL.

## Use the API v1 toolset

```python
from pydantic_ai import Agent

from pydantic_ai_famulor import FamulorToolset

agent = Agent(
    "openai:gpt-5",
    toolsets=[FamulorToolset()],  # reads FAMULOR_API_KEY
)

result = agent.run_sync("List my Famulor assistants and summarize the last 5 calls.")
print(result.output)
```

`FamulorToolset` registers dedicated tools for common operations:

| Tool | Operation |
|---|---|
| `famulor_get_me` | `GET /me` |
| `famulor_get_balance` | `GET /balance` |
| `famulor_list_assistants` / `famulor_get_assistant` | `GET /assistants`, `GET /assistants/{id}` |
| `famulor_list_calls` / `famulor_get_call` | `GET /calls`, `GET /calls/{id}` |
| `famulor_list_campaigns` / `famulor_get_campaign` | `GET /campaigns`, `GET /campaigns/{id}` |
| `famulor_list_phone_numbers` | `GET /phone-numbers` |
| `famulor_list_knowledge_bases` | `GET /knowledge-bases` |
| `famulor_list_webhook_subscriptions` | `GET /webhooks` |

It also registers generic tools so the model can reach every documented operation without receiving hundreds of tool definitions:

- `famulor_discover_operations`: search the API catalog (by words or tag) and inspect the parameter and body schema of any operation.
- `famulor_read`: run any enabled read-only (`GET`) operation.
- `famulor_write`: run write operations, only when `allow_writes=True`.

Pass `operations=[...]` with operation IDs to choose the dedicated tools, for example `FamulorToolset(operations=['listCalls', 'getCall'])`.

Invalid arguments raise [`ModelRetry`](https://ai.pydantic.dev/tools-advanced/) so the model can correct them. API errors raise [`ToolFailed`](https://ai.pydantic.dev/tools-advanced/) so the model sees the error without retrying blindly.

## Use the hosted MCP server

```python
from pydantic_ai import Agent

from pydantic_ai_famulor import famulor_mcp_toolset

# Read-only MCP tools from all 14 toolsets.
mcp = famulor_mcp_toolset()

# Or restrict the server to selected toolsets (sent as X-MCP-Toolsets):
mcp = famulor_mcp_toolset(toolsets=["calls", "campaigns"])

# Or via the query parameter:
mcp = famulor_mcp_toolset(toolsets=["calls"], via="query")  # https://app.famulor.io/mcp?toolsets=calls

agent = Agent("openai:gpt-5", toolsets=[mcp])
```

Available toolsets: `assistants`, `calls`, `campaigns`, `messaging`, `telephony`, `knowledge`, `dashboards`, `automations`, `billing`, `settings`, `platform`, `migration`, `tasks`, `milian` (see `MCP_TOOLSETS`).

By default `famulor_mcp_toolset()` hides tools that the server does not mark as read-only (`readOnlyHint`). Pass `read_only=False` to expose every tool, and `allowed_tools=[...]` to keep only named tools. `famulor_mcp_server` is an alias of `famulor_mcp_toolset`.

## Combine both

```python
from pydantic_ai import Agent

from pydantic_ai_famulor import FamulorToolset, famulor_mcp_toolset

agent = Agent(
    "openai:gpt-5",
    toolsets=[FamulorToolset(), famulor_mcp_toolset(toolsets=["knowledge"]).prefixed("mcp")],
)
```

## Direct client

```python
from pydantic_ai_famulor import FamulorClient

client = FamulorClient()
assistants = client.call("listAssistants", query={"limit": 5})
calls = await client.call_async("listCalls", query={"limit": 5})
```

For a white-label deployment, set `base_url` to your HTTPS host or its `/api/v1` URL, and `mcp_url` on `famulor_mcp_toolset()` for the corresponding MCP endpoint.

## Safety

Both the API toolset and the MCP helper are read-only by default. Enable changes explicitly:

```python
tools = FamulorToolset(
    allow_writes=True,
    allowed_operations=["listAssistants", "getAssistant", "createAssistant"],
)
```

With `allow_writes=True`, the dedicated tools `famulor_create_assistant`, `famulor_create_call` and `famulor_create_webhook_subscription` are added as well. Writes can place calls, send messages, delete data or use credits. Use write access only with human oversight, for example with Pydantic AI's [tool approval](https://ai.pydantic.dev/deferred-tools/#human-in-the-loop-tool-approval). The client does not follow redirects and does not retry failed writes.

## Webhooks

```python
from pydantic_ai_famulor import parse_webhook

# In your web framework, pass the raw request body and the X-Famulor-Signature header.
event = parse_webhook(raw_body, signature_header)  # uses FAMULOR_WEBHOOK_SECRET
print(event.event)
```

Set `FAMULOR_WEBHOOK_SECRET` to a secret of 16 to 256 characters. The same variable supplies the signing secret when an agent creates a webhook subscription, so the model never needs to see it.

## Typed models

`pydantic_ai_famulor.models` contains Pydantic models for tool arguments (`DiscoverOperationsArgs`, `OperationArgs`) and common resources (`Credential`, `Assistant`, `Call`, `Campaign`, `PhoneNumber`, `WebhookEvent`). Resource models keep extra fields returned by the API.

## Development

```bash
pip install -e . pytest pytest-asyncio ruff mypy pyright build types-jsonschema
ruff check . && ruff format --check .
mypy && pyright
pytest -m "not live"
FAMULOR_TEST_API_KEY=fam_... pytest -m live   # read-only live checks
python -m build
```

Run the read-only example with `python examples/read_only.py`.

To refresh the bundled API catalog from the [public OpenAPI specification](https://docs.famulor.io/api-reference/openapi.json):

```bash
python scripts/update_catalog.py
```

## Links

- Famulor: https://www.famulor.io
- Famulor app: https://app.famulor.io
- Famulor docs: https://docs.famulor.io
- More integrations: https://github.com/Famulor-SI

## License

Apache-2.0

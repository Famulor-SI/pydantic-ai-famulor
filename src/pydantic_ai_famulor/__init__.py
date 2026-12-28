"""Famulor for Pydantic AI: Platform API v1 toolset and hosted MCP server helper.

AgentOS: One AI agent. Every channel. https://www.famulor.io
"""

from .client import DEFAULT_BASE_URL, FamulorClient, FamulorError, Secret, catalog
from .mcp import (
    DEFAULT_MCP_URL,
    MCP_TOOLSETS,
    famulor_mcp_headers,
    famulor_mcp_server,
    famulor_mcp_toolset,
    famulor_mcp_url,
)
from .models import (
    Assistant,
    Call,
    Campaign,
    Credential,
    MCPToolsetInfo,
    OperationArgs,
    OperationSummary,
    PhoneNumber,
    WebhookEvent,
)
from .toolset import DEFAULT_OPERATIONS, FamulorToolset, famulor_toolset, operation_parameters
from .webhook import parse_webhook, verify_signature

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MCP_URL",
    "DEFAULT_OPERATIONS",
    "MCP_TOOLSETS",
    "Assistant",
    "Call",
    "Campaign",
    "Credential",
    "FamulorClient",
    "FamulorError",
    "FamulorToolset",
    "MCPToolsetInfo",
    "OperationArgs",
    "OperationSummary",
    "PhoneNumber",
    "Secret",
    "WebhookEvent",
    "__version__",
    "catalog",
    "famulor_mcp_headers",
    "famulor_mcp_server",
    "famulor_mcp_toolset",
    "famulor_mcp_url",
    "famulor_toolset",
    "operation_parameters",
    "parse_webhook",
    "verify_signature",
]

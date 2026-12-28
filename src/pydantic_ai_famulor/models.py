"""Typed Pydantic models for Famulor tool arguments and common API v1 resources."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FamulorModel(BaseModel):
    """Base model that keeps unknown fields returned by the API."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


class DiscoverOperationsArgs(BaseModel):
    """Arguments of the `famulor_discover_operations` tool."""

    model_config = ConfigDict(extra="forbid")

    search: str = Field(default="", description="Words to match, e.g. 'calls' or 'campaign lead'.")
    operation: str = Field(default="", description="Exact operation ID to describe, e.g. 'listCalls'.")
    tag: str = Field(default="", description="Only list operations with this API tag, e.g. 'Calls'.")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of operations to return.")
    offset: int = Field(default=0, ge=0, description="Number of matching operations to skip.")


class OperationArgs(BaseModel):
    """Arguments of the generic `famulor_read` and `famulor_write` tools."""

    model_config = ConfigDict(extra="forbid")

    operation: str = Field(description="Operation ID from famulor_discover_operations, e.g. 'getCall'.")
    path: dict[str, Any] | None = Field(default=None, description="Path parameters, e.g. {'id': '<uuid>'}.")
    query: dict[str, Any] | None = Field(default=None, description="Query parameters, e.g. {'limit': 10}.")
    body: Any = Field(default=None, description="JSON request body for write operations.")
    headers: dict[str, Any] | None = Field(
        default=None, description="Optional request headers declared by the operation, e.g. 'Idempotency-Key'."
    )


class OperationSummary(FamulorModel):
    """One entry in a discovery result."""

    operation: str
    method: str
    path: str
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    read_only: bool
    enabled: bool


class Credential(FamulorModel):
    """Response of `GET /me` (`getMe`)."""

    id: str | None = None
    email: str | None = None
    name: str | None = None


class Assistant(FamulorModel):
    """A Famulor assistant as returned by `listAssistants` / `getAssistant`."""

    id: str | None = None
    name: str | None = None
    type: str | None = None
    language: str | None = None


class Call(FamulorModel):
    """A call record as returned by `listCalls` / `getCall`."""

    id: str | None = None
    status: str | None = None
    direction: str | None = None
    assistant_id: str | None = None
    campaign_id: str | None = None
    to_number: str | None = None
    from_number: str | None = None
    duration: float | None = None
    summary: str | None = None
    transcript: Any = None
    created_at: str | None = None


class Campaign(FamulorModel):
    """An outbound campaign as returned by `listCampaigns` / `getCampaign`."""

    id: str | None = None
    name: str | None = None
    status: str | None = None
    assistant_id: str | None = None


class PhoneNumber(FamulorModel):
    """A phone number as returned by `listPhoneNumbers`."""

    id: str | None = None
    number: str | None = None
    status: str | None = None
    assistant_id: str | None = None


class WebhookEvent(FamulorModel):
    """A verified Famulor webhook delivery."""

    event: str | None = None
    type: str | None = None
    data: Any = None


class MCPToolsetInfo(FamulorModel):
    """One request-selectable group on the hosted Famulor MCP server."""

    name: str
    description: str = ""

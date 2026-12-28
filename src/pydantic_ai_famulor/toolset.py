"""Pydantic AI `FunctionToolset` covering the Famulor Platform API v1."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from typing import Any

import httpx
from pydantic_ai.exceptions import ModelRetry, ToolFailed
from pydantic_ai.tools import Tool, ToolAnnotations
from pydantic_ai.toolsets import FunctionToolset

from .client import FamulorClient, FamulorError, Secret, catalog, dump, snake
from .models import DiscoverOperationsArgs, OperationArgs

DEFAULT_OPERATIONS: tuple[str, ...] = (
    "getMe",
    "getBalance",
    "listAssistants",
    "getAssistant",
    "listCalls",
    "getCall",
    "listCampaigns",
    "getCampaign",
    "listPhoneNumbers",
    "listKnowledgeBases",
    "listWebhookSubscriptions",
    "createAssistant",
    "createCall",
    "createWebhookSubscription",
)

READ_ONLY_INSTRUCTIONS = (
    "Famulor tools give access to the Famulor Platform API v1 (AI voice and messaging agents). "
    "Use the dedicated famulor_* tools for common tasks. For anything else, call "
    "famulor_discover_operations to find an operation ID and inspect its parameters, then call famulor_read. "
    "Only read operations are enabled."
)
WRITE_INSTRUCTIONS = (
    "Famulor tools give access to the Famulor Platform API v1 (AI voice and messaging agents). "
    "Use the dedicated famulor_* tools for common tasks. For anything else, call "
    "famulor_discover_operations to find an operation ID and inspect its parameters, then call famulor_read "
    "for read operations or famulor_write for operations that change data. Writes can place calls, send messages, "
    "delete data or use credits: only perform a write when the user explicitly asked for it."
)


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or [], "additionalProperties": False}


def _matches(search: str, text: str) -> bool:
    words = search.lower().split()
    text = text.lower()
    return all(w in text for w in words)


def _collect_defs(value: Any, out: dict[str, Any]) -> None:
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/") and ref.split("/")[-1] not in out:
            name = ref.split("/")[-1]
            out[name] = catalog()["$defs"][name]
            _collect_defs(out[name], out)
        for v in value.values():
            _collect_defs(v, out)
    elif isinstance(value, list):
        for v in value:
            _collect_defs(v, out)


def operation_parameters(operation: str, include_body: bool = True) -> dict[str, Any]:
    """Build a JSON schema describing the arguments of one REST operation."""
    op = catalog()["operations"][operation]
    props: dict[str, Any] = {}
    required: list[str] = []
    for loc, arg in (("path", "path"), ("query", "query"), ("header", "headers")):
        ps = [p for p in op["parameters"] if p["in"] == loc]
        if not ps:
            continue
        sub: dict[str, Any] = {}
        req: list[str] = []
        for p in ps:
            schema = copy.deepcopy(p["schema"])
            if p.get("description") and "description" not in schema:
                schema["description"] = p["description"]
            sub[p["name"]] = schema
            if p["required"]:
                req.append(p["name"])
        props[arg] = _obj(sub, req)
        if req:
            required.append(arg)
    if "body" in op:
        if include_body:
            props["body"] = copy.deepcopy(op["body"]["schema"])
            if op["body"]["content_type"] == "multipart/form-data":
                body = copy.deepcopy(FamulorClient.expand(op["body"]["schema"]))
                for name, schema in body.get("properties", {}).items():
                    if schema.get("format") == "binary":
                        body["properties"][name] = _obj(
                            {
                                "filename": {"type": "string"},
                                "content_base64": {"type": "string"},
                                "content_type": {"type": "string"},
                            },
                            ["content_base64"],
                        )
                props["body"] = body
        else:
            props["body"] = {"description": "Request body. Use famulor_discover_operations to inspect its schema."}
        if op["body"]["required"]:
            required.append("body")
    result = _obj(props, required)
    defs: dict[str, Any] = {}
    _collect_defs(result, defs)
    if defs:
        result["$defs"] = defs
    return result


def is_read_operation(operation: str) -> bool:
    """Return whether an operation is a GET (read-only) operation."""
    op = catalog()["operations"].get(operation)
    return op is not None and op["method"] == "GET"


class FamulorToolset(FunctionToolset[Any]):
    """Pydantic AI toolset covering the complete Famulor Platform API v1.

    By default only read operations are enabled. Set `allow_writes=True` to enable writes.
    Dedicated tools cover common operations; `famulor_discover_operations`, `famulor_read` and
    `famulor_write` give access to every documented operation without sending hundreds of tool
    definitions to the model.
    """

    def __init__(
        self,
        api_key: str | Secret | None = None,
        base_url: str | None = None,
        *,
        allow_writes: bool = False,
        allowed_operations: Sequence[str] | None = None,
        operations: Sequence[str] | None = None,
        webhook_secret: str | Secret | None = None,
        timeout: float = 30.0,
        max_response_chars: int = 30000,
        instructions: bool = True,
        id: str | None = "famulor",
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
        client: FamulorClient | None = None,
    ) -> None:
        """Create the toolset.

        Args:
            api_key: Famulor API key (`fam_...`). Defaults to the `FAMULOR_API_KEY` environment variable.
            base_url: Optional white-label HTTPS host or its `/api/v1` URL.
            allow_writes: Enable operations that change data (POST, PUT, PATCH, DELETE).
            allowed_operations: Optional allowlist of operation IDs.
            operations: Operation IDs exposed as dedicated tools. Defaults to `DEFAULT_OPERATIONS`.
            webhook_secret: Secret used when creating webhook subscriptions. Defaults to `FAMULOR_WEBHOOK_SECRET`.
            timeout: HTTP timeout in seconds.
            max_response_chars: Responses longer than this are truncated.
            instructions: Add toolset instructions that explain how to use the tools.
            id: Toolset ID, stable for durable execution.
            transport: Optional sync httpx transport (for tests).
            async_transport: Optional async httpx transport (for tests).
            client: Optional preconfigured `FamulorClient`.
        """
        self.client = client or FamulorClient(
            api_key,
            base_url,
            allow_writes=allow_writes,
            allowed_operations=list(allowed_operations) if allowed_operations is not None else None,
            webhook_secret=webhook_secret,
            timeout=timeout,
            transport=transport,
            async_transport=async_transport,
        )
        self.allow_writes = self.client.allow_writes
        self.max_response_chars = max_response_chars
        ops = catalog()["operations"]
        selected = list(operations) if operations is not None else [o for o in DEFAULT_OPERATIONS if o in ops]
        unknown = [o for o in selected if o not in ops]
        if unknown:
            raise ValueError("Unknown Famulor operations: " + ", ".join(unknown))
        self.operations = selected

        super().__init__(
            id=id,
            instructions=(WRITE_INSTRUCTIONS if self.allow_writes else READ_ONLY_INSTRUCTIONS)
            if instructions
            else None,
        )
        self.add_function(
            self.discover,
            takes_ctx=False,
            name="famulor_discover_operations",
            description=(
                "Search the Famulor API v1 catalog of operations. Pass an exact operation ID to see its full "
                "parameter and body schema."
            ),
            annotations=ToolAnnotations(read_only=True, open_world=False),
        )
        self.add_tool(self._generic("famulor_read", write=False))
        if self.allow_writes:
            self.add_tool(self._generic("famulor_write", write=True))
        for operation in selected:
            if self.client.permitted(operation):
                self.add_tool(self._dedicated(operation))

    @property
    def tool_names(self) -> list[str]:
        """Names of the tools registered in this toolset."""
        return list(self.tools)

    def _dump(self, value: Any) -> str:
        return dump(value, self.max_response_chars)

    def discover(
        self,
        search: str = "",
        operation: str = "",
        tag: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> str:
        """Search or describe enabled API operations."""
        args = DiscoverOperationsArgs(search=search, operation=operation, tag=tag, limit=limit, offset=offset)
        ops = catalog()["operations"]
        if args.operation:
            if not self.client.permitted(args.operation):
                raise ModelRetry(f"Famulor operation {args.operation} is unknown or not enabled")
            op = ops[args.operation]
            return self._dump(
                {
                    "operation": args.operation,
                    "method": op["method"],
                    "path": op["path"],
                    "summary": op["summary"],
                    "read_only": op["method"] == "GET",
                    "parameters": operation_parameters(args.operation),
                }
            )
        found = []
        for name, op in ops.items():
            if args.tag and args.tag.lower() not in [t.lower() for t in op["tags"]]:
                continue
            if _matches(args.search, " ".join([name, op["method"], op["path"], op["summary"], *op["tags"]])):
                found.append(
                    {
                        "operation": name,
                        "method": op["method"],
                        "path": op["path"],
                        "summary": op["summary"],
                        "tags": op["tags"],
                        "read_only": op["method"] == "GET",
                        "enabled": self.client.permitted(name),
                    }
                )
        return self._dump(
            {"total": len(found), "offset": args.offset, "operations": found[args.offset : args.offset + args.limit]}
        )

    def _check(self, operation: str, write: bool) -> None:
        op = catalog()["operations"].get(operation)
        if op is None:
            raise ModelRetry(f"Unknown Famulor operation: {operation}. Use famulor_discover_operations.")
        if (op["method"] != "GET") != write:
            kind = "write" if write else "read"
            raise ModelRetry(f"Operation {operation} cannot be used with this {kind} tool")
        if not self.client.permitted(operation):
            raise ToolFailed(f"Famulor operation {operation} is not enabled")

    async def _execute(
        self,
        operation: str,
        path: dict[str, Any] | None,
        query: dict[str, Any] | None,
        body: Any,
        headers: dict[str, Any] | None,
    ) -> str:
        try:
            result = await self.client.call_async(operation, path, query, body, headers)
        except ValueError as exc:
            raise ModelRetry(str(exc)) from None
        except FamulorError as exc:
            raise ToolFailed(str(exc)) from None
        return self._dump(result)

    def _generic(self, name: str, write: bool) -> Tool[Any]:
        async def run(
            operation: str,
            path: dict[str, Any] | None = None,
            query: dict[str, Any] | None = None,
            body: Any = None,
            headers: dict[str, Any] | None = None,
        ) -> str:
            self._check(operation, write)
            return await self._execute(operation, path, query, body, headers)

        schema = OperationArgs.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        if not write:
            schema["properties"].pop("body", None)
        description = (
            "Run a Famulor API v1 write operation (POST, PUT, PATCH or DELETE). Writes can change data, send "
            "messages, place calls or use credits; only proceed when the user explicitly asked for it."
            if write
            else "Run any enabled read-only Famulor API v1 operation (GET). Use famulor_discover_operations first."
        )
        tool = Tool.from_schema(
            function=run,
            name=name,
            description=description,
            json_schema=schema,
        )
        tool.metadata = {**(tool.metadata or {}), "famulor": "api-v1", "write": write}
        tool.annotations = ToolAnnotations(read_only=not write)
        return tool

    def _dedicated(self, operation: str) -> Tool[Any]:
        op = catalog()["operations"][operation]
        write = op["method"] != "GET"

        async def run(
            path: dict[str, Any] | None = None,
            query: dict[str, Any] | None = None,
            body: Any = None,
            headers: dict[str, Any] | None = None,
        ) -> str:
            if not self.client.permitted(operation):
                raise ToolFailed(f"Famulor operation {operation} is not enabled")
            return await self._execute(operation, path, query, body, headers)

        description = f"{op['summary']} ({op['method']} {op['path']})."
        if write:
            description += " This changes data; only call it when the user explicitly asked for it."
        tool = Tool.from_schema(
            function=run,
            name="famulor_" + snake(operation),
            description=description,
            json_schema=operation_parameters(operation),
        )
        tool.metadata = {**(tool.metadata or {}), "famulor": "api-v1", "operation": operation, "write": write}
        tool.annotations = ToolAnnotations(
            read_only=not write,
            destructive=True if op["method"] == "DELETE" else None,
        )
        return tool


def famulor_toolset(*args: Any, **kwargs: Any) -> FamulorToolset:
    """Convenience factory for `FamulorToolset`."""
    return FamulorToolset(*args, **kwargs)


__all__ = [
    "DEFAULT_OPERATIONS",
    "FamulorToolset",
    "famulor_toolset",
    "is_read_operation",
    "operation_parameters",
]

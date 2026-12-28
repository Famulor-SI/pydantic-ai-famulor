from __future__ import annotations

import json

import httpx
import pytest
from conftest import TEST_KEY, Recorder
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelRetry, ToolFailed
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel

from pydantic_ai_famulor import FamulorToolset, catalog, operation_parameters


def make(recorder: Recorder, **kwargs) -> FamulorToolset:
    return FamulorToolset(TEST_KEY, transport=recorder.transport, async_transport=recorder.transport, **kwargs)


def test_default_tools_are_read_only(recorder: Recorder) -> None:
    ts = make(recorder)
    assert ts.tool_names[:2] == ["famulor_discover_operations", "famulor_read"]
    assert "famulor_write" not in ts.tool_names
    assert "famulor_create_call" not in ts.tool_names
    assert "famulor_list_calls" in ts.tool_names
    assert ts.id == "famulor"
    for tool in ts.tools.values():
        assert tool.annotations is not None and tool.annotations.read_only is True


def test_write_tools_when_enabled(recorder: Recorder) -> None:
    ts = make(recorder, allow_writes=True)
    assert "famulor_write" in ts.tool_names
    assert "famulor_create_call" in ts.tool_names
    assert ts.tools["famulor_create_call"].annotations.read_only is False


def test_custom_operations(recorder: Recorder) -> None:
    ts = make(recorder, operations=["getMe", "createCall"])
    assert ts.tool_names == ["famulor_discover_operations", "famulor_read", "famulor_get_me"]
    ts = make(recorder, operations=["getMe", "createCall"], allow_writes=True)
    assert "famulor_create_call" in ts.tool_names
    with pytest.raises(ValueError, match="Unknown Famulor operations"):
        make(recorder, operations=["nope"])
    ts = make(recorder, operations=[])
    assert ts.tool_names == ["famulor_discover_operations", "famulor_read"]


def test_allowed_operations_filters_dedicated(recorder: Recorder) -> None:
    ts = make(recorder, allowed_operations=["getMe"])
    assert ts.tool_names == ["famulor_discover_operations", "famulor_read", "famulor_get_me"]


def test_discover_lists_and_describes(recorder: Recorder) -> None:
    ts = make(recorder)
    listing = json.loads(ts.discover(search="calls"))
    assert listing["total"] > 0
    assert all("operation" in o for o in listing["operations"])
    described = json.loads(ts.discover(operation="getCall"))
    assert described["method"] == "GET"
    assert "path" in described["parameters"]["properties"]
    tagged = json.loads(ts.discover(tag="Calls", limit=5))
    assert len(tagged["operations"]) <= 5
    with pytest.raises(ModelRetry):
        ts.discover(operation="createCall")  # write not enabled
    with pytest.raises(ValidationError):
        ts.discover(limit=0)
    page = json.loads(ts.discover(limit=2, offset=1))
    assert page["offset"] == 1 and len(page["operations"]) == 2


def test_operation_parameters_include_defs() -> None:
    schema = operation_parameters("createCall")
    assert "body" in schema["properties"]
    assert "$defs" in schema or "$ref" not in json.dumps(schema)
    assert operation_parameters("getMe")["properties"] == {}
    assert "query" in operation_parameters("listCalls")["properties"]
    multipart = next(
        n for n, o in catalog()["operations"].items() if o.get("body", {}).get("content_type") == "multipart/form-data"
    )
    assert "content_base64" in json.dumps(operation_parameters(multipart))


def test_schemas_are_objects(recorder: Recorder) -> None:
    ts = make(recorder, allow_writes=True)
    for tool in ts.tools.values():
        schema = tool.function_schema.json_schema
        assert schema["type"] == "object"
    assert "body" not in ts.tools["famulor_read"].function_schema.json_schema["properties"]
    assert "body" in ts.tools["famulor_write"].function_schema.json_schema["properties"]


async def test_generic_read_calls_api(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/calls/c1")] = httpx.Response(200, json={"data": {"id": "c1", "summary": "ok"}})
    ts = make(recorder)
    out = await ts.tools["famulor_read"].function(operation="getCall", path={"id": "c1"})
    assert json.loads(out)["data"]["id"] == "c1"


async def test_generic_read_rejects_writes(recorder: Recorder) -> None:
    ts = make(recorder, allow_writes=True)
    with pytest.raises(ModelRetry, match="cannot be used with this read tool"):
        await ts.tools["famulor_read"].function(operation="createCall", body={})
    with pytest.raises(ModelRetry, match="Unknown Famulor operation"):
        await ts.tools["famulor_read"].function(operation="nope")
    assert recorder.requests == []


async def test_generic_write(recorder: Recorder) -> None:
    ts = make(recorder, allow_writes=True)
    with pytest.raises(ModelRetry, match="cannot be used with this write tool"):
        await ts.tools["famulor_write"].function(operation="getMe")
    recorder.responses[("POST", "/api/v1/assistants")] = httpx.Response(201, json={"data": {"id": "n"}})
    out = await ts.tools["famulor_write"].function(operation="createAssistant", body={"name": "Test"})
    assert "n" in out or recorder.requests


async def test_validation_errors_become_model_retry(recorder: Recorder) -> None:
    ts = make(recorder)
    with pytest.raises(ModelRetry, match="required"):
        await ts.tools["famulor_get_call"].function()


async def test_api_errors_become_tool_failed(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(401, json={"message": "bad"})
    ts = make(recorder)
    with pytest.raises(ToolFailed, match="HTTP 401"):
        await ts.tools["famulor_get_me"].function()


async def test_disabled_operation_tool_failed(recorder: Recorder) -> None:
    ts = make(recorder, allowed_operations=["getMe", "listCalls"])
    with pytest.raises(ToolFailed, match="not enabled"):
        await ts.tools["famulor_read"].function(operation="listAssistants")


async def test_dedicated_disabled_after_allowlist_change(recorder: Recorder) -> None:
    ts = make(recorder)
    ts.client.allowed_operations = ["getMe"]
    with pytest.raises(ToolFailed, match="not enabled"):
        await ts.tools["famulor_list_calls"].function()


async def test_response_truncation(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(200, json={"data": "x" * 500})
    ts = make(recorder, max_response_chars=50)
    out = await ts.tools["famulor_get_me"].function()
    assert json.loads(out)["truncated"] is True


def _scripted(calls: list[tuple[str, dict]]):
    state = {"i": 0}

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        i = state["i"]
        state["i"] += 1
        if i < len(calls):
            name, args = calls[i]
            return ModelResponse(parts=[ToolCallPart(tool_name=name, args=args)])
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(model)


async def test_agent_run_with_function_model(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/assistants")] = httpx.Response(
        200, json={"data": [{"id": "a1", "name": "Sales"}]}
    )
    ts = make(recorder)
    agent = Agent(
        _scripted([("famulor_list_assistants", {"query": {"limit": 3}}), ("famulor_read", {"operation": "getMe"})]),
        toolsets=[ts],
    )
    result = await agent.run("List my assistants")
    assert result.output == "done"
    returns = [p for m in result.all_messages() for p in m.parts if isinstance(p, ToolReturnPart)]
    assert len(returns) == 2
    assert "Sales" in str(returns[0].content)
    assert recorder.requests[0].url.params["limit"] == "3"
    assert recorder.requests[1].url.path == "/api/v1/me"


async def test_agent_sees_tool_definitions_and_instructions(recorder: Recorder) -> None:
    seen: dict = {}

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen["tools"] = sorted(t.name for t in info.function_tools)
        seen["instructions"] = info.instructions
        return ModelResponse(parts=[TextPart("ok")])

    agent = Agent(FunctionModel(model), toolsets=[make(recorder)])
    await agent.run("hi")
    assert "famulor_list_assistants" in seen["tools"]
    assert "famulor_write" not in seen["tools"]
    assert "famulor_discover_operations" in (seen["instructions"] or "")

    agent = Agent(FunctionModel(model), toolsets=[make(recorder, instructions=False)])
    await agent.run("hi")
    assert not seen["instructions"]


async def test_agent_model_retry_on_bad_arguments(recorder: Recorder) -> None:
    ts = make(recorder)
    agent = Agent(_scripted([("famulor_get_call", {}), ("famulor_get_me", {})]), toolsets=[ts], retries=2)
    result = await agent.run("Get call")
    assert result.output == "done"


async def test_test_model_calls_all_tools(recorder: Recorder) -> None:
    ts = make(recorder, operations=["getMe"])
    agent = Agent(TestModel(call_tools=["famulor_get_me"]), toolsets=[ts])
    result = await agent.run("me")
    assert recorder.requests and recorder.requests[0].url.path == "/api/v1/me"
    assert result.output


def test_factory() -> None:
    from pydantic_ai_famulor import famulor_toolset

    assert isinstance(famulor_toolset(TEST_KEY), FamulorToolset)

from __future__ import annotations

import httpx
import pytest
from conftest import TEST_KEY, Recorder, body_json

from pydantic_ai_famulor import FamulorClient, FamulorError, Secret, catalog
from pydantic_ai_famulor.client import normalize_host


def test_catalog_covers_full_api() -> None:
    ops = catalog()["operations"]
    assert len(ops) >= 600
    assert {o["method"] for o in ops.values()} <= {"GET", "POST", "PUT", "PATCH", "DELETE"}
    assert catalog()["source"] == "https://docs.famulor.io/api-reference/openapi.json"


def test_webhook_secret_hidden_from_schema() -> None:
    body = catalog()["operations"]["createWebhookSubscription"]["body"]["schema"]
    assert "secret" not in str(body.get("properties", {})) or "secret" not in body.get("properties", {})


async def test_get_sends_bearer_and_user_agent(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/assistants")] = httpx.Response(200, json={"data": [{"id": "a1"}]})
    client = FamulorClient(TEST_KEY, transport=recorder.transport, async_transport=recorder.transport)
    result = await client.call_async("listAssistants", query={"limit": 5})
    assert result == {"data": [{"id": "a1"}]}
    req = recorder.requests[0]
    assert req.headers["authorization"] == f"Bearer {TEST_KEY}"
    assert "pydantic-ai-famulor" in req.headers["user-agent"]
    assert req.url.params["limit"] == "5"
    assert client.call("listAssistants") == {"data": [{"id": "a1"}]}


def test_key_from_env(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.setenv("FAMULOR_API_KEY", TEST_KEY)
    client = FamulorClient(async_transport=recorder.transport, transport=recorder.transport)
    client.call("getMe")
    assert recorder.requests[0].headers["authorization"] == f"Bearer {TEST_KEY}"


def test_missing_key(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.delenv("FAMULOR_API_KEY", raising=False)
    client = FamulorClient(transport=recorder.transport)
    with pytest.raises(FamulorError, match="not configured"):
        client.call("getMe")
    assert recorder.requests == []


def test_secret_repr_hides_value() -> None:
    assert TEST_KEY not in repr(Secret(TEST_KEY))
    assert TEST_KEY not in repr(FamulorClient(TEST_KEY).api_key)


def test_writes_blocked_by_default(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    with pytest.raises(FamulorError, match="not enabled"):
        client.call("createCall", body={"assistant_id": "x", "to_number": "+4930123456"})
    assert recorder.requests == []


def test_allowed_operations(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, allowed_operations=["getMe"], transport=recorder.transport)
    client.call("getMe")
    with pytest.raises(FamulorError, match="not enabled"):
        client.call("listAssistants")
    with pytest.raises(ValueError, match="Unknown Famulor operations"):
        FamulorClient(TEST_KEY, allowed_operations=["nope"])


def test_unknown_operation_and_params(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    with pytest.raises(ValueError, match="Unknown Famulor operation"):
        client.call("doesNotExist")
    with pytest.raises(ValueError, match="Unknown query"):
        client.call("listAssistants", query={"bogus": 1})
    with pytest.raises(ValueError, match="path.id is required"):
        client.call("getAssistant")
    with pytest.raises(ValueError, match="not a valid identifier"):
        client.call("getAssistant", path={"id": "../me"})


def test_path_is_encoded(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    client.call("getAssistant", path={"id": "abc def"})
    assert recorder.requests[0].url.raw_path == b"/api/v1/assistants/abc%20def"


def test_write_with_body(recorder: Recorder) -> None:
    recorder.responses[("POST", "/api/v1/assistants")] = httpx.Response(201, json={"data": {"id": "new"}})
    client = FamulorClient(TEST_KEY, allow_writes=True, transport=recorder.transport)
    schema = catalog()["operations"]["createAssistant"]["body"]["schema"]
    body = _minimal_body(schema)
    result = client.call("createAssistant", body=body)
    assert result == {"data": {"id": "new"}}
    assert body_json(recorder.requests[0]) == body


def _minimal_body(schema: dict) -> dict:
    if "$ref" in schema:
        schema = catalog()["$defs"][schema["$ref"].split("/")[-1]]
    out = {}
    props = schema.get("properties", {})
    for name in schema.get("required", []):
        p = props.get(name, {})
        if "$ref" in p:
            p = catalog()["$defs"][p["$ref"].split("/")[-1]]
        t = p.get("type")
        if "enum" in p:
            out[name] = p["enum"][0]
        elif t == "string":
            out[name] = "00000000-0000-4000-8000-000000000000" if p.get("format") == "uuid" else "Test"
        elif t == "integer":
            out[name] = 1
        elif t == "boolean":
            out[name] = True
        elif t == "array":
            out[name] = []
        else:
            out[name] = {}
    return out


def test_webhook_subscription_injects_secret(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.setenv("FAMULOR_WEBHOOK_SECRET", "0123456789abcdef")
    client = FamulorClient(TEST_KEY, allow_writes=True, transport=recorder.transport)
    client.call("createWebhookSubscription", body={"url": "https://example.com/hook", "events": ["call.completed"]})
    sent = body_json(recorder.requests[0])
    assert sent["secret"] == "0123456789abcdef"
    with pytest.raises(ValueError, match="Do not pass the webhook secret"):
        client.call(
            "createWebhookSubscription",
            body={"url": "https://example.com/hook", "events": ["call.completed"], "secret": "x" * 16},
        )


async def test_webhook_subscription_injects_secret_async(recorder: Recorder) -> None:
    client = FamulorClient(
        TEST_KEY, allow_writes=True, webhook_secret="fedcba9876543210", async_transport=recorder.transport
    )
    await client.call_async(
        "createWebhookSubscription", body={"url": "https://example.com/hook", "events": ["call.completed"]}
    )
    assert body_json(recorder.requests[0])["secret"] == "fedcba9876543210"


async def test_webhook_secret_async_from_env(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.setenv("FAMULOR_WEBHOOK_SECRET", "asyncasyncasync12")
    client = FamulorClient(TEST_KEY, allow_writes=True, async_transport=recorder.transport)
    await client.call_async(
        "createWebhookSubscription", body={"url": "https://example.com/hook", "events": ["call.completed"]}
    )
    assert body_json(recorder.requests[0])["secret"] == "asyncasyncasync12"


async def test_webhook_secret_async_missing(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.delenv("FAMULOR_WEBHOOK_SECRET", raising=False)
    client = FamulorClient(TEST_KEY, allow_writes=True, async_transport=recorder.transport)
    with pytest.raises(FamulorError, match="FAMULOR_WEBHOOK_SECRET"):
        await client.call_async(
            "createWebhookSubscription", body={"url": "https://example.com/hook", "events": ["call.completed"]}
        )


async def test_webhook_secret_async_passed_in_body(recorder: Recorder) -> None:
    client = FamulorClient(
        TEST_KEY, allow_writes=True, webhook_secret="fedcba9876543210", async_transport=recorder.transport
    )
    with pytest.raises(ValueError, match="Do not pass the webhook secret"):
        await client.call_async(
            "createWebhookSubscription",
            body={"url": "https://example.com/hook", "events": ["call.completed"], "secret": "y" * 16},
        )


async def test_webhook_secret_async_too_short(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, allow_writes=True, webhook_secret="short", async_transport=recorder.transport)
    with pytest.raises(ValueError, match="16-256"):
        await client.call_async(
            "createWebhookSubscription", body={"url": "https://example.com/hook", "events": ["call.completed"]}
        )


async def test_async_write_and_errors(recorder: Recorder) -> None:
    recorder.responses[("DELETE", "/api/v1/assistants/a1")] = httpx.Response(500, json={"message": "boom"})
    client = FamulorClient(TEST_KEY, allow_writes=True, async_transport=recorder.transport)
    if "deleteAssistant" in catalog()["operations"]:
        with pytest.raises(FamulorError, match="may have succeeded"):
            await client.call_async("deleteAssistant", path={"id": "a1"})


def test_http_errors(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(
        401, json={"error": {"code": "unauthorized", "message": "bad key"}}
    )
    with pytest.raises(FamulorError, match="HTTP 401: unauthorized: bad key") as exc:
        client.call("getMe")
    assert exc.value.status_code == 401
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(302, headers={"location": "https://evil.example"})
    with pytest.raises(FamulorError, match="redirect"):
        client.call("getMe")
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(
        200, content=b"nope", headers={"content-type": "application/json"}
    )
    with pytest.raises(FamulorError, match="invalid JSON"):
        client.call("getMe")
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(204)
    assert client.call("getMe") == {"data": None}
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(
        200, content=b"abc", headers={"content-type": "audio/mpeg"}
    )
    assert client.call("getMe")["size_bytes"] == 3


def test_transport_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = FamulorClient(TEST_KEY, transport=httpx.MockTransport(boom))
    with pytest.raises(FamulorError, match="ConnectError"):
        client.call("getMe")


async def test_async_transport_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = FamulorClient(TEST_KEY, async_transport=httpx.MockTransport(boom))
    with pytest.raises(FamulorError, match="ReadTimeout"):
        await client.call_async("getMe")


async def test_async_http_error(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(403, json={"message": "forbidden"})
    client = FamulorClient(TEST_KEY, async_transport=recorder.transport)
    with pytest.raises(FamulorError, match="HTTP 403: forbidden"):
        await client.call_async("getMe")


async def test_async_redirect(recorder: Recorder) -> None:
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(301, headers={"location": "https://evil.example"})
    client = FamulorClient(TEST_KEY, async_transport=recorder.transport)
    with pytest.raises(FamulorError, match="redirect"):
        await client.call_async("getMe")


async def test_async_invalid_json_and_binary(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, async_transport=recorder.transport)
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(
        200, content=b"{", headers={"content-type": "application/json"}
    )
    with pytest.raises(FamulorError, match="invalid JSON"):
        await client.call_async("getMe")
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(200, content=b"")
    assert await client.call_async("getMe") == {"data": None}
    recorder.responses[("GET", "/api/v1/me")] = httpx.Response(
        200, content=b"zz", headers={"content-type": "application/pdf"}
    )
    assert (await client.call_async("getMe"))["content_type"] == "application/pdf"


async def test_async_validation(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, async_transport=recorder.transport)
    with pytest.raises(ValueError):
        await client.call_async("getAssistant", path={"id": "a/b"})
    with pytest.raises(FamulorError):
        await client.call_async("createCall", body={})


async def test_query_arrays(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, async_transport=recorder.transport)
    # find a query param that accepts arrays, if any
    for name, op in catalog()["operations"].items():
        if op["method"] != "GET":
            continue
        for p in op["parameters"]:
            if (
                p["in"] == "query"
                and p["schema"].get("type") == "array"
                and not any(q["in"] == "path" for q in op["parameters"])
            ):
                items = p["schema"].get("items", {})
                vals = items.get("enum", ["a", "b"])[:2] or ["a"]
                await client.call_async(name, query={p["name"]: vals})
                assert len(recorder.requests) == 1
                return
    pytest.skip("no array query parameter in catalog")


def test_invalid_key_characters(recorder: Recorder) -> None:
    client = FamulorClient("fam bad", transport=recorder.transport)
    with pytest.raises(FamulorError, match="invalid characters"):
        client.call("getMe")


def test_secret_type_error() -> None:
    with pytest.raises(TypeError):
        FamulorClient(123)  # type: ignore[arg-type]


def test_secret_from_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CUSTOM_FAM", TEST_KEY)
    assert Secret.from_env_var("CUSTOM_FAM").resolve_value() == TEST_KEY
    assert Secret().resolve_value() is None
    assert "env_var" in repr(Secret.from_env_var("CUSTOM_FAM"))


async def test_multipart_upload(recorder: Recorder) -> None:
    import base64

    opname = next(
        n for n, o in catalog()["operations"].items() if o.get("body", {}).get("content_type") == "multipart/form-data"
    )
    client = FamulorClient(
        TEST_KEY, allow_writes=True, async_transport=recorder.transport, transport=recorder.transport
    )
    schema = FamulorClient.expand(catalog()["operations"][opname]["body"]["schema"])
    binary = [n for n, p in schema.get("properties", {}).items() if p.get("format") == "binary"]
    assert binary
    body = {
        binary[0]: {
            "filename": "a.txt",
            "content_base64": base64.b64encode(b"hello").decode(),
            "content_type": "text/plain",
        },
        "kind": "logo",
    }
    path = {p["name"]: "id1" for p in catalog()["operations"][opname]["parameters"] if p["in"] == "path"}
    await client.call_async(opname, path=path or None, body=body)
    client.call(opname, path=path or None, body=body)
    assert b"hello" in recorder.requests[0].content
    with pytest.raises(ValueError, match="content_base64 is invalid"):
        await client.call_async(opname, path=path or None, body={binary[0]: {"content_base64": "!!!"}, "kind": "logo"})
    with pytest.raises(ValueError, match="must contain"):
        client.call(opname, path=path or None, body={binary[0]: "raw", "kind": "logo"})


def test_body_not_accepted(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    with pytest.raises(ValueError, match="does not accept a request body"):
        client.call("getMe", body={"a": 1})


def test_required_body(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, allow_writes=True, transport=recorder.transport)
    with pytest.raises(ValueError, match="body is required"):
        client.call("createCall")


def test_unknown_path_and_header(recorder: Recorder) -> None:
    client = FamulorClient(TEST_KEY, transport=recorder.transport)
    with pytest.raises(ValueError, match="Unknown path"):
        client.call("getMe", path={"id": "x"})


def test_base_url_validation() -> None:
    assert normalize_host(None, "/api/v1", "https://app.famulor.io/api/v1") == "https://app.famulor.io/api/v1"
    assert normalize_host("https://voice.example.com", "/api/v1", "x") == "https://voice.example.com/api/v1"
    assert normalize_host("https://voice.example.com/api/v1/", "/api/v1", "x") == "https://voice.example.com/api/v1"
    for bad in [
        "http://voice.example.com",
        "https://app.famulor.de",
        "https://u:p@x.io",
        "https://x.io:8443",
        "https://x.io/other",
        "https://x.io?a=1",
    ]:
        with pytest.raises(ValueError):
            normalize_host(bad, "/api/v1", "x")


def test_dump_truncates() -> None:
    from pydantic_ai_famulor.client import dump

    assert dump({"a": 1}) == '{"a": 1}'
    assert '"truncated": true' in dump({"a": "x" * 100}, max_chars=10)

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

TEST_KEY = "fam_unit_test_key"


class Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: dict[tuple[str, str], httpx.Response] = {}
        self.default = httpx.Response(200, json={"data": []})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.get((request.method, request.url.path), self.default)
        # Build a fresh response each time so a stored response can be replayed.
        return httpx.Response(response.status_code, headers=response.headers, content=response.content)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


def body_json(request: httpx.Request) -> Any:
    return json.loads(request.content.decode())

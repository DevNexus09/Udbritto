import json
import logging
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient

from app.db import get_session
from app.logs import JsonFormatter
from app.main import app


async def test_ready_ok_and_security_headers(client: AsyncClient) -> None:
    r = await client.get("/api/health/ready")
    assert (r.status_code, r.json()) == (200, {"status": "ok"})
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "max-age" in r.headers["strict-transport-security"]


async def test_ready_503_when_db_down(client: AsyncClient) -> None:
    class Down:
        async def execute(self, *_: object) -> None:
            raise OSError("connection refused")

    async def down() -> AsyncIterator[Down]:
        yield Down()

    saved = app.dependency_overrides[get_session]
    app.dependency_overrides[get_session] = down
    try:
        r = await client.get("/api/health/ready")
    finally:
        app.dependency_overrides[get_session] = saved
    assert (r.status_code, r.json()) == (503, {"status": "db_unavailable"})


async def test_request_log_has_template_and_no_pii(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "udbritto.request")
    await client.post(
        "/api/auth/otp/verify?phone=01711111111",
        json={"phone": "01711111111", "code": "000000"},
        headers={"x-cloud-trace-context": "abc123/1;o=1"},
    )
    rec = next(r for r in caplog.records if r.name == "udbritto.request")
    line = json.loads(JsonFormatter().format(rec))
    assert line["path"] == "/api/auth/otp/verify" and line["method"] == "POST"
    assert line["request_id"] == "abc123" and isinstance(line["ms"], float)
    assert "01711111111" not in json.dumps(line)

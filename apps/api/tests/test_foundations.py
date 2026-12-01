"""Shared building blocks from PLAN Phase 0: idempotency, pagination, jobs, upload confirm."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.idempotency import idempotency_key, remember, replay
from app.models import JobRun, Notification, User
from app.pagination import PageParams, paginate
from app.services import storage


async def _user(db: AsyncSession) -> User:
    u = User(
        first_name="T",
        last_name="U",
        username="tester",
        email="tester@example.com",
        password_hash="!",
    )
    db.add(u)
    await db.commit()
    return u


async def test_idempotency_replays_stored_response(db: AsyncSession) -> None:
    u = await _user(db)
    key = idempotency_key(str(uuid.uuid4()))
    assert await replay(db, u.id, key) is None
    remember(db, u.id, key, 201, {"id": "x", "at": datetime(2026, 1, 1, tzinfo=UTC)})
    await db.commit()
    again = await replay(db, u.id, key)
    assert again is not None and again.status_code == 201
    assert json.loads(bytes(again.body)) == {"id": "x", "at": "2026-01-01T00:00:00+00:00"}
    assert await replay(db, u.id, None) is None  # no header: nothing stored or replayed
    with pytest.raises(HTTPException) as e:
        idempotency_key("not-a-uuid")
    assert e.value.detail == "idempotency_key_invalid"


async def test_pagination_has_no_gaps_or_repeats(db: AsyncSession) -> None:
    u = await _user(db)
    # One transaction: all 250 share created_at, so the id tie-break does the work.
    db.add_all(Notification(user_id=u.id, type="verification", payload={}) for _ in range(250))
    await db.commit()
    seen: list[int] = []
    p = PageParams(limit=100)
    pages = 0
    while True:
        page = await paginate(db, select(Notification), Notification, p)
        seen += [n.id for n in page.items]
        pages += 1
        if page.next_cursor is None:
            break
        p = PageParams(cursor=page.next_cursor, limit=100)
    assert pages == 3 and len(seen) == 250 and len(set(seen)) == 250
    assert seen == sorted(seen, reverse=True)  # newest first
    with pytest.raises(HTTPException):
        await paginate(db, select(Notification), Notification, PageParams(cursor="!!"))


async def test_jobs_record_runs_and_health(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "s" * 32
    monkeypatch.setattr(get_settings(), "jobs_secret", secret)
    health = "/api/internal/jobs/health"
    assert (await client.get(health)).status_code == 503  # never ran
    r = await client.post("/api/internal/jobs/deadline-reminders", headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 0}
    run = (await db.scalars(select(JobRun))).one()
    assert (run.name, run.ok, run.detail) == ("deadline-reminders", True, {"reminded": 0})
    r = await client.get(health)
    assert (r.status_code, r.json()) == (
        503,
        {
            "deadline-reminders": "ok",
            "orphan-photos": "stale",
            "order-lifecycle": "stale",
            "notify-drain": "stale",
            "monthly-invoices": "stale",
            "trust-scores": "stale",
            "listing-reminders": "stale",
        },
    )
    for name in (
        "orphan-photos",
        "order-lifecycle",
        "notify-drain",
        "monthly-invoices",
        "trust-scores",
        "listing-reminders",
    ):
        now = datetime.now(UTC)
        db.add(JobRun(name=name, started_at=now, finished_at=now, ok=True))
    await db.commit()
    assert (await client.get(health)).status_code == 200
    run.finished_at = datetime.now(UTC) - timedelta(minutes=21)  # older than 2 × 10 min
    await db.commit()
    assert (await client.get(health)).status_code == 503


class FakeS3:
    def __init__(self, head: dict[str, Any]) -> None:
        self.head = head
        self.deleted: list[str] = []

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        return self.head

    def delete_object(self, Bucket: str, Key: str) -> None:  # noqa: N803
        self.deleted.append(Key)


async def test_upload_confirm(monkeypatch: pytest.MonkeyPatch) -> None:
    ok = FakeS3({"ContentLength": 1000, "ContentType": "image/jpeg"})
    monkeypatch.setattr(storage, "_client", lambda: ok)
    await storage.confirm("b", "k", 2000, {"image/jpeg"})
    assert ok.deleted == []
    for head in (
        {"ContentLength": 5000, "ContentType": "image/jpeg"},  # too big
        {"ContentLength": 10, "ContentType": "text/html"},  # wrong type
    ):
        bad = FakeS3(head)
        monkeypatch.setattr(storage, "_client", lambda bad=bad: bad)
        with pytest.raises(HTTPException) as e:
            await storage.confirm("b", "k", 2000, {"image/jpeg"})
        assert e.value.detail == "upload_invalid" and bad.deleted == ["k"]


def test_local_storage_round_trip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(storage, "LOCAL_ROOT", tmp_path)
    s3 = storage._LocalS3()
    url = s3.generate_presigned_url("put_object", {"Bucket": "b", "Key": "l/x.jpg"}, 60)
    assert url == "/api/dev-storage/b/l/x.jpg"
    p = storage.local_path("b", "l/x.jpg")
    assert p is not None
    p.parent.mkdir(parents=True)
    p.write_bytes(b"abc")
    p.with_name("x.jpg.type").write_text("image/jpeg")
    assert s3.head_object(Bucket="b", Key="l/x.jpg") == {
        "ContentLength": 3,
        "ContentType": "image/jpeg",
    }
    [page] = s3.get_paginator("list_objects_v2").paginate(Bucket="b", Prefix="l/")
    assert [o["Key"] for o in page["Contents"]] == ["l/x.jpg"]
    s3.delete_objects(Bucket="b", Delete={"Objects": [{"Key": "l/x.jpg"}]})
    assert not p.exists()
    assert storage.local_path("b", "../../etc/passwd") is None

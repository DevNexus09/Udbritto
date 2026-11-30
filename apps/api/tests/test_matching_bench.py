"""PLAN M4: p95 of GET /needs/{id}/matches < 300 ms with 200 active listings.
Not CI-gated (shared runners are noisy).
Run: RUN_BENCH=1 uv run pytest tests/test_matching_bench.py -s
"""

import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, Org
from tests.test_need_fulfilment import post_need
from tests.test_orders import H, orgs  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not os.environ.get("RUN_BENCH"), reason="set RUN_BENCH=1")


async def test_matches_p95(client: AsyncClient, orgs: dict[str, H], db: AsyncSession) -> None:  # noqa: F811
    now = datetime.now(UTC)
    donors = [
        Org(
            id=uuid.uuid4(),
            type="restaurant",
            name_bn=f"রেস্তোরাঁ {i}",
            lat=23.7808 + (i % 5) * 0.004,
            lng=90.4152 + (i // 5) * 0.004,
            address="ঢাকা",
            verification_status="approved",
        )
        for i in range(20)
    ]
    db.add_all(donors)
    await db.flush()
    db.add_all(
        Listing(
            org_id=donors[i % 20].id,
            kind="cooked_meal",
            title_bn=f"খাবার {i}",
            quantity=Decimal(10 + i % 30),
            qty_remaining=Decimal(10 + i % 30),
            unit="portion",
            price_per_unit=i % 40,
            storage="hot_held",
            cooked_at=now,
            pickup_from=now,
            deadline=now + timedelta(hours=3),
        )
        for i in range(200)
    )
    await db.commit()
    nid = await post_need(client, orgs["ngo"], quantity=60, max_budget_total=5000)
    times = []
    for _ in range(40):
        t = time.perf_counter()
        r = await client.get(f"/api/needs/{nid}/matches", headers=orgs["ngo"])
        times.append(time.perf_counter() - t)
        assert r.status_code == 200
    p95 = sorted(times)[int(len(times) * 0.95) - 1]
    print(f"matches p95: {p95 * 1000:.0f} ms")
    assert p95 < 0.3

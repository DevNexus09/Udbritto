"""Field-level accuracy of the listing parser against real Claude calls (costs money).

Run before any prompt or model change:  RUN_EVAL=1 uv run pytest tests/eval -s
"""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app.services.listing_parser import ListingDraft, parse_listing

CASES = Path(__file__).with_name("listings_bn.jsonl")
FIELDS = ("kind", "quantity", "price_per_unit", "deadline", "unit")  # unit only where given
TARGET = 0.9  # PLAN §6 Phase 3 exit check


def _same(field: str, got: ListingDraft, want: Any) -> bool:
    value = getattr(got, field)
    if field == "deadline":
        if want is None or value is None:
            return want is None and value is None
        return bool(abs((value - datetime.fromisoformat(want)).total_seconds()) <= 60)
    return bool(value == want)


@pytest.mark.skipif(not os.environ.get("RUN_EVAL"), reason="set RUN_EVAL=1 (calls the API)")
async def test_field_accuracy() -> None:
    cases = [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]
    gate = asyncio.Semaphore(5)

    async def run(case: dict[str, Any]) -> ListingDraft:
        async with gate:
            return await parse_listing(case["text"], datetime.fromisoformat(case["now"]))

    drafts = await asyncio.gather(*(run(c) for c in cases))
    score = {f: 0 for f in FIELDS}
    seen = {f: 0 for f in FIELDS}
    for case, d in zip(cases, drafts, strict=True):
        for f in FIELDS:
            if f not in case["expect"]:
                continue
            seen[f] += 1
            if _same(f, d, case["expect"][f]):
                score[f] += 1
            else:
                print(
                    f"MISS {f}: want {case['expect'][f]!r} got {getattr(d, f)!r} | {case['text']}"
                )
    acc = {f: n / seen[f] for f, n in score.items()}
    print("accuracy:", {f: f"{a:.0%}" for f, a in acc.items()})
    assert all(a >= TARGET for a in acc.values()), acc

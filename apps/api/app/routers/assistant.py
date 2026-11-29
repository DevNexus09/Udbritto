import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import AssistantMessage, Org, User
from app.services import assistant

router = APIRouter(prefix="/assistant", tags=["assistant"])


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


def _sse(event: dict[str, object]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chat")
async def chat(
    body: ChatIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> StreamingResponse:
    """Server-sent events: text deltas, result cards, then {"type": "done"}."""
    now = datetime.now(UTC)
    used = await db.scalar(
        select(func.count()).where(
            AssistantMessage.user_id == user.id,
            AssistantMessage.role == "user",
            AssistantMessage.created_at > now - timedelta(days=1),
        )
    )
    if (used or 0) >= get_settings().assistant_messages_per_user_per_day:
        raise HTTPException(429, "too_many_requests")
    rows = (
        await db.execute(
            select(AssistantMessage.role, AssistantMessage.content)
            .where(
                AssistantMessage.user_id == user.id,
                AssistantMessage.created_at > now - timedelta(days=30),
            )
            .order_by(AssistantMessage.id.desc())
            .limit(assistant.HISTORY_TURNS)
        )
    ).all()
    messages = assistant.history_params([(r, c) for r, c in reversed(rows)], body.text)
    # Saved before the call: failed calls count toward the daily limit too.
    db.add(AssistantMessage(user_id=user.id, role="user", content=body.text))
    await db.commit()
    org = await db.get(Org, user.org_id) if user.org_id else None
    tools = assistant.Tools(db, user, org, now)

    async def events() -> AsyncIterator[str]:
        reply: list[str] = []
        try:
            async for ev in assistant.chat(tools, messages):
                if ev["type"] == "text":
                    reply.append(ev["text"])
                yield _sse(ev)
        # TypeError is what the SDK raises when no API key or profile is configured.
        except (anthropic.AnthropicError, TypeError):  # outage, no key, rate limit
            logging.getLogger(__name__).exception("assistant call failed")
            yield _sse({"type": "error", "code": "ai_failed"})
        if reply:
            db.add(
                AssistantMessage(user_id=user.id, role="assistant", content="".join(reply)[:8000])
            )
            await db.commit()
        yield _sse({"type": "done"})

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )

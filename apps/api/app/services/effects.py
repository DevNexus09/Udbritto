"""Side effects that run after the main change is committed (notifications, alerts). The user's
action already succeeded, so a failure here is logged and reported, never returned as a 500."""

import logging
from collections.abc import Awaitable

import sentry_sdk

log = logging.getLogger("udbritto.effects")


async def after_commit(effect: Awaitable[object]) -> None:
    # A DB error here leaves the session needing rollback, so later effects in the same request
    # fail (logged) too. Notifications are safe: their outbox rows were committed with the change,
    # and the notify-drain job delivers whatever this path didn't.
    try:
        await effect
    except Exception as e:  # noqa: BLE001 — by design: nothing here may fail the request
        log.exception("post-commit side effect failed")  # the request id is added by logs.py
        sentry_sdk.capture_exception(e)

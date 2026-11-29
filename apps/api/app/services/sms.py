import logging

from app.config import get_settings

log = logging.getLogger("udbritto.sms")


async def send_sms(phone: str, text: str) -> None:
    backend = get_settings().sms_backend
    if backend == "console":
        # shortcut: dev-only backend that logs the message; add the chosen BD gateway before pilot.
        log.warning("SMS to %s: %s", phone, text)
        return
    raise RuntimeError(f"Unknown SMS backend {backend}")

"""Web Push (VAPID) notifications for print events."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from flashforge_core.store import Store
from py_vapid import Vapid01
from pywebpush import WebPushException, webpush

log = logging.getLogger("flashforge_monitor.push")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Pusher:
    def __init__(self, store: Store, data_dir: Path, subject: str) -> None:
        self.store = store
        self.subject = subject
        key_file = data_dir / "vapid_private.pem"
        data_dir.mkdir(parents=True, exist_ok=True)
        if key_file.exists():
            self._vapid = Vapid01.from_file(str(key_file))
        else:
            self._vapid = Vapid01()
            self._vapid.generate_keys()
            self._vapid.save_key(str(key_file))
            key_file.chmod(0o600)
        public = self._vapid.public_key
        assert public is not None
        raw = public.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.public_key = _b64url(raw)
        self._key_file = key_file

    def _send(self, sub: dict[str, Any], payload: str) -> bool:
        """Returns False when the subscription is gone and should be removed."""
        try:
            webpush(
                subscription_info={
                    "endpoint": sub["endpoint"],
                    "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
                },
                data=payload,
                vapid_private_key=str(self._key_file),
                vapid_claims={"sub": self.subject},
                ttl=3600,
                timeout=10,
            )
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            if status in (404, 410):
                return False
            log.warning("push failed (%s): %s", status, error)
        except Exception as error:
            log.warning("push failed: %s", error)
        return True

    async def notify(self, title: str, body: str, tag: str) -> None:
        subs = self.store.subscriptions()
        if not subs:
            return
        payload = json.dumps({"title": title, "body": body, "tag": tag})
        results = await asyncio.gather(*(asyncio.to_thread(self._send, s, payload) for s in subs))
        for sub, alive in zip(subs, results, strict=True):
            if not alive:
                self.store.remove_subscription(sub["endpoint"])


MESSAGES = {
    "started": ("Print started", "{file}"),
    "finished": ("Print finished", "{file} is done."),
    "cancelled": ("Print cancelled", "{file} was stopped."),
    "error": ("Printer error", "{file} stopped with an error."),
    "paused": ("Print paused", "{file} is paused."),
}
# Which events send a push. "started" and "resumed" are noise.
PUSH_EVENTS = {"finished", "cancelled", "error", "paused"}

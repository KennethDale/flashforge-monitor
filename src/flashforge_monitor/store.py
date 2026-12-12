"""SQLite storage: print history and push subscriptions."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  file TEXT NOT NULL,
  started REAL NOT NULL,
  ended REAL,
  result TEXT NOT NULL DEFAULT 'running',
  max_progress REAL NOT NULL DEFAULT 0,
  layers INTEGER
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
  endpoint TEXT PRIMARY KEY,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  user TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # --- jobs ---------------------------------------------------------------------------------
    def start_job(self, file: str, started: float | None = None) -> int:
        cur = self._db.execute("INSERT INTO jobs (file, started) VALUES (?, ?)", (file, started or time.time()))
        self._db.commit()
        return int(cur.lastrowid or 0)

    def update_job(self, job_id: int, *, max_progress: float, layers: int | None, file: str | None = None) -> None:
        self._db.execute(
            "UPDATE jobs SET max_progress = ?, layers = COALESCE(?, layers), file = COALESCE(?, file) WHERE id = ?",
            (max_progress, layers, file or None, job_id),
        )
        self._db.commit()

    def finish_job(self, job_id: int, result: str, ended: float | None = None) -> None:
        self._db.execute("UPDATE jobs SET result = ?, ended = ? WHERE id = ?", (result, ended or time.time(), job_id))
        self._db.commit()

    def running_job(self) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM jobs WHERE result = 'running' ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def abandon_stale(self, keep_id: int | None) -> None:
        """Mark any other 'running' rows as unknown (left over from a crash)."""
        self._db.execute(
            "UPDATE jobs SET result = 'unknown', ended = COALESCE(ended, started) "
            "WHERE result = 'running' AND id IS NOT ?",
            (keep_id,),
        )
        self._db.commit()

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # --- push ---------------------------------------------------------------------------------
    def add_subscription(self, endpoint: str, p256dh: str, auth: str, user: str = "") -> None:
        self._db.execute(
            "INSERT INTO push_subscriptions (endpoint, p256dh, auth, user, created) VALUES (?,?,?,?,?) "
            "ON CONFLICT(endpoint) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, user = excluded.user",
            (endpoint, p256dh, auth, user, time.time()),
        )
        self._db.commit()

    def remove_subscription(self, endpoint: str) -> None:
        self._db.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
        self._db.commit()

    def subscriptions(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._db.execute("SELECT * FROM push_subscriptions")]

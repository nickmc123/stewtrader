"""SQLite persistence: pending confirmations, standing (triggered) orders, and a
full audit trail of every instruction and what became of it."""

import json
import sqlite3
import time
import uuid
from typing import Optional

from .schemas import OrderIntent

SCHEMA = """
CREATE TABLE IF NOT EXISTS pending_confirmations (
    id TEXT PRIMARY KEY,
    intent_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS standing_orders (
    id TEXT PRIMARY KEY,
    intent_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'  -- active | executed | cancelled | failed
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    instruction TEXT,
    intent_json TEXT,
    outcome TEXT NOT NULL,
    detail TEXT
);
"""


class Store:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ---- confirmations -------------------------------------------------

    def add_pending(self, intent: OrderIntent) -> str:
        cid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO pending_confirmations (id, intent_json, created_at) VALUES (?, ?, ?)",
            (cid, intent.model_dump_json(), time.time()),
        )
        self.conn.commit()
        return cid

    def pop_pending(self, cid: str, ttl_seconds: int) -> Optional[OrderIntent]:
        row = self.conn.execute(
            "SELECT intent_json, created_at FROM pending_confirmations WHERE id = ?", (cid,)
        ).fetchone()
        self.conn.execute("DELETE FROM pending_confirmations WHERE id = ?", (cid,))
        self.conn.commit()
        if row is None or time.time() - row["created_at"] > ttl_seconds:
            return None
        return OrderIntent.model_validate_json(row["intent_json"])

    # ---- standing orders -------------------------------------------------

    def add_standing(self, intent: OrderIntent) -> str:
        sid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO standing_orders (id, intent_json, created_at) VALUES (?, ?, ?)",
            (sid, intent.model_dump_json(), time.time()),
        )
        self.conn.commit()
        return sid

    def active_standing(self) -> list[tuple[str, OrderIntent]]:
        rows = self.conn.execute(
            "SELECT id, intent_json FROM standing_orders WHERE status = 'active'"
        ).fetchall()
        return [(r["id"], OrderIntent.model_validate_json(r["intent_json"])) for r in rows]

    def set_standing_status(self, sid: str, status: str):
        self.conn.execute("UPDATE standing_orders SET status = ? WHERE id = ?", (status, sid))
        self.conn.commit()

    # ---- audit -------------------------------------------------

    def audit(self, outcome: str, instruction: str = "", intent: Optional[OrderIntent] = None, detail: str = ""):
        self.conn.execute(
            "INSERT INTO audit_log (ts, instruction, intent_json, outcome, detail) VALUES (?, ?, ?, ?, ?)",
            (time.time(), instruction, intent.model_dump_json() if intent else None, outcome, detail),
        )
        self.conn.commit()

    def recent_audit(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT ts, instruction, intent_json, outcome, detail FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                "ts": r["ts"],
                "instruction": r["instruction"],
                "intent": json.loads(r["intent_json"]) if r["intent_json"] else None,
                "outcome": r["outcome"],
                "detail": r["detail"],
            }
            for r in rows
        ]

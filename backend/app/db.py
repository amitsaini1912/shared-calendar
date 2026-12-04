"""MongoDB Atlas persistence for event metadata and conflict logs.

Falls back to an in-memory store when MONGODB_URI is unset (local dev/tests).
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from .config import get_settings

log = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MemoryStore:
    def __init__(self):
        self.meta: dict[str, dict] = {}
        self.logs: list[dict] = []
        self.audit: list[dict] = []

    def upsert_meta(self, event_id: str, fields: dict) -> None:
        doc = self.meta.setdefault(event_id, {"event_id": event_id, "created_at": utcnow()})
        doc.update(fields)
        doc["updated_at"] = utcnow()

    def get_meta(self, ids: list[str]) -> dict[str, dict]:
        return {i: self.meta[i] for i in ids if i in self.meta}

    def mark_deleted(self, event_id: str, by: str) -> None:
        self.upsert_meta(event_id, {"deleted": True, "deleted_by": by})

    def log_conflict(self, doc: dict) -> None:
        self.logs.append({**doc, "at": utcnow()})

    def recent_conflicts(self, limit: int = 50) -> list[dict]:
        return list(reversed(self.logs))[:limit]

    def log_action(self, doc: dict) -> None:
        self.audit.append({**doc, "at": utcnow()})


class MongoStore:
    def __init__(self, uri: str, db: str):
        import certifi
        from pymongo import MongoClient

        # Small pool + short timeouts suit serverless runtimes. certifi's CA
        # bundle avoids CERTIFICATE_VERIFY_FAILED on macOS python.org builds.
        self._client = MongoClient(
            uri, maxPoolSize=5, serverSelectionTimeoutMS=5000, tz_aware=True, tlsCAFile=certifi.where()
        )
        d = self._client[db]
        self._meta = d["event_meta"]
        self._logs = d["conflict_logs"]
        self._audit = d["audit_log"]
        self._meta.create_index("event_id", unique=True)

    def upsert_meta(self, event_id: str, fields: dict) -> None:
        self._meta.update_one(
            {"event_id": event_id},
            {"$set": {**fields, "updated_at": utcnow()}, "$setOnInsert": {"created_at": utcnow()}},
            upsert=True,
        )

    def get_meta(self, ids: list[str]) -> dict[str, dict]:
        if not ids:
            return {}
        return {d["event_id"]: d for d in self._meta.find({"event_id": {"$in": ids}}, {"_id": 0})}

    def mark_deleted(self, event_id: str, by: str) -> None:
        self.upsert_meta(event_id, {"deleted": True, "deleted_by": by})

    def log_conflict(self, doc: dict) -> None:
        self._logs.insert_one({**doc, "at": utcnow()})

    def recent_conflicts(self, limit: int = 50) -> list[dict]:
        return list(self._logs.find({}, {"_id": 0}).sort("at", -1).limit(limit))

    def log_action(self, doc: dict) -> None:
        self._audit.insert_one({**doc, "at": utcnow()})


class SafeStore:
    """Mongo is secondary to Google Calendar (the source of truth): a failed
    metadata/log write must never turn a successful calendar change into a 500.
    Writes are logged and skipped; reads raise 503."""

    _READS = {"get_meta", "recent_conflicts"}

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        fn = getattr(self._inner, name)

        def call(*a, **kw):
            try:
                return fn(*a, **kw)
            except Exception as e:  # noqa: BLE001
                log.error("MongoDB %s failed: %s", name, type(e).__name__)
                if name in self._READS:
                    from fastapi import HTTPException

                    raise HTTPException(503, "Database temporarily unavailable")
                return None

        return call


_store: Any = None


def get_store():
    global _store
    if _store is None:
        s = get_settings()
        if s.mongodb_uri:
            try:
                _store = SafeStore(MongoStore(s.mongodb_uri, s.mongodb_db))
            except Exception as e:  # noqa: BLE001 - bad URI / unreachable at startup
                log.error("MongoDB init failed (%s); using in-memory store", type(e).__name__)
                return SafeStore(MemoryStore())
        else:
            _store = MemoryStore()
    return _store


def set_store(store) -> None:
    global _store
    _store = store

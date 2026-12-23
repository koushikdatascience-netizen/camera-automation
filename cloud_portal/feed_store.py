from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any


class LatestFeedCache:
    """In-memory latest-frame relay. Frames are never written to disk."""

    def __init__(self, stale_after_seconds: float = 12.0, min_interval_seconds: float = 0.4):
        self._lock = threading.RLock()
        self._frames: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self.stale_after_seconds = stale_after_seconds
        self.min_interval_seconds = min_interval_seconds

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def put(self, tenant_id: str, site_id: str, edge_id: str, camera_id: str, frame: bytes) -> str:
        received = self._now()
        key = (tenant_id, site_id, edge_id, camera_id)
        with self._lock:
            previous = self._frames.get(key)
            if previous and (received - previous["received_at"]).total_seconds() < self.min_interval_seconds:
                raise ValueError("Frame rate limit exceeded for this camera.")
            self._frames[key] = {"frame": frame, "received_at": received}
            expired = [old_key for old_key, value in self._frames.items() if (received - value["received_at"]).total_seconds() > 60]
            for old_key in expired:
                self._frames.pop(old_key, None)
        return received.isoformat()

    def list_feeds(self, tenant_id: str) -> list[dict[str, Any]]:
        now = self._now()
        items = []
        with self._lock:
            expired = [key for key, value in self._frames.items() if (now - value["received_at"]).total_seconds() > 60]
            for key in expired:
                self._frames.pop(key, None)
            for (tenant, site, edge, camera), value in self._frames.items():
                if tenant != tenant_id:
                    continue
                age = (now - value["received_at"]).total_seconds()
                items.append({
                    "tenant_id": tenant,
                    "site_id": site,
                    "edge_id": edge,
                    "camera_id": camera,
                    "last_frame_at": value["received_at"].isoformat(),
                    "online": age <= self.stale_after_seconds,
                })
        return sorted(items, key=lambda item: (item["site_id"], item["camera_id"]))

    def get(self, tenant_id: str, site_id: str, camera_id: str) -> dict[str, Any] | None:
        now = self._now()
        with self._lock:
            candidates = [
                (key, value) for key, value in self._frames.items()
                if key[0] == tenant_id and key[1] == site_id and key[3] == camera_id
            ]
            if not candidates:
                return None
            key, value = max(candidates, key=lambda item: item[1]["received_at"])
            age = (now - value["received_at"]).total_seconds()
            if age > self.stale_after_seconds:
                return None
            return {
                "frame": value["frame"],
                "edge_id": key[2],
                "received_at": value["received_at"].isoformat(),
            }

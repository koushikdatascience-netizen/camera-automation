from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any


@dataclass
class SyncRunResult:
    enabled: bool
    blocked: bool = False
    synced: int = 0
    failed: int = 0
    workers_synced: int = 0
    message: str = ""

    def model_dump(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "blocked": self.blocked,
            "synced": self.synced,
            "failed": self.failed,
            "workers_synced": self.workers_synced,
            "message": self.message,
        }


class EdgeSyncWorker:
    """Best-effort local queue drain for cloud portal/mobile visibility."""

    def __init__(self, store, cloud_client, edge_config, sync_config, license_manager):
        self.store = store
        self.cloud_client = cloud_client
        self.edge_config = edge_config
        self.sync_config = sync_config
        self.license_manager = license_manager
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.last_run_at: str | None = None
        self.last_result: dict[str, Any] | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="edge-sync-worker", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            delay = max(2.0, float(getattr(self.sync_config, "interval_seconds", 15.0)))
            self._stop.wait(delay)

    def run_once(self) -> SyncRunResult:
        with self._lock:
            if not self.cloud_client.enabled():
                result = SyncRunResult(enabled=False, message="Cloud sync is disabled.")
                self._remember(result)
                return result

            heartbeat_error = None
            try:
                self.cloud_client.heartbeat(self.edge_config, {
                    "state": "online",
                    "sync_worker_running": bool(self._thread and self._thread.is_alive()),
                    "reported_at": self.store.now(),
                })
            except Exception as exc:
                heartbeat_error = str(exc)

            license_status = self.license_manager.status()
            if not license_status.active:
                result = SyncRunResult(enabled=True, blocked=True, message=license_status.reason)
                extra = {"license": license_status.model_dump()}
                if heartbeat_error:
                    extra["heartbeat_error"] = heartbeat_error
                self._remember(result, extra)
                return result

            workers_synced = 0
            worker_sync_error = None
            try:
                workers = self.cloud_client.fetch_workers(self.edge_config)
                workers_synced = self.store.sync_cloud_workers(workers)
            except Exception as exc:
                worker_sync_error = str(exc)

            synced = 0
            failed = 0
            for row in self.store.queued_events(getattr(self.sync_config, "batch_size", 50)):
                try:
                    event = json.loads(row["payload_json"])
                    self.cloud_client.post_event(self.edge_config, event)
                    self.store.mark_event_synced(row["id"])
                    synced += 1
                except Exception as exc:
                    self.store.mark_event_failed(row["id"], str(exc))
                    failed += 1

            messages = []
            if heartbeat_error:
                messages.append("Heartbeat failed: " + heartbeat_error)
            if worker_sync_error:
                messages.append("Worker roster sync failed: " + worker_sync_error)
            result = SyncRunResult(enabled=True, synced=synced, failed=failed, workers_synced=workers_synced, message="; ".join(messages))
            self._remember(result)
            return result

    def status(self) -> dict[str, Any]:
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "enabled": self.cloud_client.enabled(),
            "last_run_at": self.last_run_at,
            "last_result": self.last_result,
        }

    def _remember(self, result: SyncRunResult, extra: dict[str, Any] | None = None) -> None:
        data = result.model_dump()
        if extra:
            data.update(extra)
        self.last_result = data
        self.last_run_at = self.store.now()

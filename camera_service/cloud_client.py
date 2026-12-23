from __future__ import annotations

from typing import Any

import requests


class CloudSyncClient:
    def __init__(self, config):
        self.config = config

    def enabled(self) -> bool:
        return bool(self.config.enabled and self.config.base_url and self.config.api_token)

    def event_envelope(self, edge_config, event: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": "edge.event.v1",
            "edge_id": edge_config.edge_id,
            "tenant_id": edge_config.tenant_id,
            "site_id": edge_config.site_id,
            "event_id": event.get("event_id"),
            "event_type": event.get("event_type"),
            "event_time": event.get("event_time"),
            "store_id": event.get("store_id"),
            "camera_id": event.get("camera_id"),
            "payload": event,
        }

    def post_event(self, edge_config, event: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled():
            raise RuntimeError("cloud sync is disabled")

        payload = self.event_envelope(edge_config, event)
        response = requests.post(
            self.config.base_url.rstrip("/") + "/edge/v1/events",
            json=payload,
            headers={"Authorization": f"Bearer {self.config.api_token}"},
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        return response.json() if response.content else {"ok": True}

    def post_frame(self, edge_config, camera_id: str, frame: bytes) -> dict[str, Any]:
        if not self.enabled():
            raise RuntimeError("cloud sync is disabled")
        response = requests.post(
            self.config.base_url.rstrip("/") + f"/edge/v1/feeds/{camera_id}/frame",
            data=frame,
            headers={
                "Authorization": f"Bearer {self.config.api_token}",
                "Content-Type": "image/jpeg",
            },
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        return response.json() if response.content else {"ok": True}

    def fetch_workers(self, edge_config) -> list[dict[str, Any]]:
        if not self.enabled():
            raise RuntimeError("cloud sync is disabled")
        response = requests.get(
            self.config.base_url.rstrip("/") + "/edge/v1/workers",
            headers={"Authorization": f"Bearer {self.config.api_token}"},
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        return payload.get("items", []) if isinstance(payload, dict) else []

    def heartbeat(self, edge_config, status: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled():
            raise RuntimeError("cloud sync is disabled")

        payload = {
            "edge_id": edge_config.edge_id,
            "tenant_id": edge_config.tenant_id,
            "site_id": edge_config.site_id,
            "status": status,
        }
        response = requests.post(
            self.config.base_url.rstrip("/") + "/edge/v1/heartbeat",
            json=payload,
            headers={"Authorization": f"Bearer {self.config.api_token}"},
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        return response.json() if response.content else {"ok": True}

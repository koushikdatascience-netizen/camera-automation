from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class PortalStore:
    def __init__(self, path: str = "data/cloud_portal.db"):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tenants(id TEXT PRIMARY KEY, name TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sites(id TEXT NOT NULL, tenant_id TEXT NOT NULL, name TEXT, created_at TEXT NOT NULL, PRIMARY KEY(id, tenant_id));
                CREATE TABLE IF NOT EXISTS edge_machines(id TEXT NOT NULL, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, last_seen_at TEXT NOT NULL, PRIMARY KEY(id, tenant_id, site_id));
                CREATE TABLE IF NOT EXISTS edge_cameras(
                    tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, edge_id TEXT NOT NULL,
                    camera_id TEXT NOT NULL, name TEXT NOT NULL, source_type TEXT NOT NULL,
                    camera_role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                    online INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'UNKNOWN',
                    last_seen_at TEXT NOT NULL,
                    PRIMARY KEY(tenant_id,site_id,edge_id,camera_id)
                );
                CREATE INDEX IF NOT EXISTS idx_edge_cameras_scope ON edge_cameras(tenant_id,site_id,edge_id);
                CREATE TABLE IF NOT EXISTS edge_events(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, edge_id TEXT NOT NULL, store_id TEXT, camera_id TEXT, event_type TEXT NOT NULL, event_time TEXT NOT NULL, received_at TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN', acknowledged_at TEXT);
                CREATE INDEX IF NOT EXISTS idx_edge_events_tenant_time ON edge_events(tenant_id, site_id, event_time);
                CREATE INDEX IF NOT EXISTS idx_edge_events_type ON edge_events(tenant_id, event_type, event_time);
                """
            )
            self._ensure_column(conn, "edge_events", "status", "TEXT NOT NULL DEFAULT 'OPEN'")
            self._ensure_column(conn, "edge_events", "acknowledged_at", "TEXT")

    @staticmethod
    def _ensure_column(conn, table: str, column: str, definition: str) -> None:
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def ingest_event(self, envelope: dict[str, Any]) -> dict[str, Any]:
        tenant_id = str(envelope["tenant_id"])
        site_id = str(envelope["site_id"])
        edge_id = str(envelope["edge_id"])
        event_id = str(envelope["event_id"])
        now = self.now()
        with self._lock, self._conn() as conn:
            conn.execute("INSERT OR IGNORE INTO tenants(id,name,created_at) VALUES(?,?,?)", (tenant_id, tenant_id, now))
            conn.execute("INSERT OR IGNORE INTO sites(id,tenant_id,name,created_at) VALUES(?,?,?,?)", (site_id, tenant_id, site_id, now))
            conn.execute("INSERT OR REPLACE INTO edge_machines(id,tenant_id,site_id,last_seen_at) VALUES(?,?,?,?)", (edge_id, tenant_id, site_id, now))
            conn.execute(
                "INSERT OR IGNORE INTO edge_events(id,tenant_id,site_id,edge_id,store_id,camera_id,event_type,event_time,received_at,payload_json,status) VALUES(?,?,?,?,?,?,?,?,?,?,'OPEN')",
                (
                    event_id,
                    tenant_id,
                    site_id,
                    edge_id,
                    envelope.get("store_id"),
                    envelope.get("camera_id"),
                    envelope.get("event_type"),
                    envelope.get("event_time"),
                    now,
                    json.dumps(envelope),
                ),
            )
        return {"ok": True, "event_id": event_id, "tenant_id": tenant_id, "site_id": site_id}

    def sync_edge_cameras(self, tenant_id: str, site_id: str, edge_id: str, cameras: list[dict[str, Any]]) -> int:
        now = self.now()
        accepted = []
        for item in cameras[:256]:
            if not isinstance(item, dict):
                continue
            camera_id = str(item.get("camera_id") or "").strip()[:128]
            if not camera_id:
                continue
            accepted.append((
                tenant_id, site_id, edge_id, camera_id,
                str(item.get("name") or camera_id)[:128],
                str(item.get("source_type") or "unknown")[:32],
                str(item.get("camera_role") or "GENERAL")[:32],
                1 if item.get("enabled", True) else 0,
                1 if item.get("online", False) else 0,
                str(item.get("state") or "UNKNOWN")[:32],
                now,
            ))
        with self._lock, self._conn() as conn:
            conn.execute(
                "DELETE FROM edge_cameras WHERE tenant_id=? AND site_id=? AND edge_id=?",
                (tenant_id, site_id, edge_id),
            )
            if accepted:
                conn.executemany(
                    """INSERT INTO edge_cameras(
                        tenant_id,site_id,edge_id,camera_id,name,source_type,camera_role,
                        enabled,online,state,last_seen_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    accepted,
                )
        return len(accepted)

    def list_cameras(self, tenant_id: str, site_id: str | None = None) -> list[dict[str, Any]]:
        query = """SELECT c.*, m.last_seen_at AS edge_last_seen_at
                   FROM edge_cameras c
                   LEFT JOIN edge_machines m
                     ON m.id=c.edge_id AND m.tenant_id=c.tenant_id AND m.site_id=c.site_id
                   WHERE c.tenant_id=?"""
        args: list[Any] = [tenant_id]
        if site_id:
            query += " AND c.site_id=?"
            args.append(site_id)
        query += " ORDER BY c.site_id,c.edge_id,c.name"
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(query, args).fetchall()]

    def list_events(self, tenant_id: str, site_id: str | None = None, event_type: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        query = "SELECT * FROM edge_events WHERE tenant_id=?"
        args: list[Any] = [tenant_id]
        if site_id:
            query += " AND site_id=?"
            args.append(site_id)
        if event_type:
            query += " AND event_type=?"
            args.append(event_type)
        query += " ORDER BY event_time DESC LIMIT ?"
        args.append(max(1, min(500, int(limit))))
        with self._conn() as conn:
            rows = conn.execute(query, args).fetchall()
            return [dict(row) | {"payload": json.loads(row["payload_json"])} for row in rows]

    def list_alerts(self, tenant_id: str, site_id: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        query = """SELECT * FROM edge_events WHERE tenant_id=? AND (
            UPPER(event_type) LIKE '%ALERT%' OR UPPER(event_type) LIKE '%INCIDENT%'
            OR UPPER(event_type) LIKE '%UNKNOWN%' OR UPPER(event_type) LIKE '%SECURITY%'
            OR UPPER(event_type) LIKE '%CASH%'
        )"""
        args: list[Any] = [tenant_id]
        if site_id:
            query += " AND site_id=?"
            args.append(site_id)
        if status:
            query += " AND status=?"
            args.append(status.upper())
        query += " ORDER BY event_time DESC LIMIT ?"
        args.append(max(1, min(500, int(limit))))
        with self._conn() as conn:
            rows = conn.execute(query, args).fetchall()
            return [dict(row) | {"payload": json.loads(row["payload_json"])} for row in rows]

    def acknowledge_alert(self, tenant_id: str, alert_id: str) -> dict[str, Any] | None:
        with self._lock, self._conn() as conn:
            cur = conn.execute(
                "UPDATE edge_events SET status='ACKNOWLEDGED', acknowledged_at=? WHERE id=? AND tenant_id=? AND (UPPER(event_type) LIKE '%ALERT%' OR UPPER(event_type) LIKE '%INCIDENT%' OR UPPER(event_type) LIKE '%UNKNOWN%' OR UPPER(event_type) LIKE '%SECURITY%' OR UPPER(event_type) LIKE '%CASH%')",
                (self.now(), alert_id, tenant_id)
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM edge_events WHERE id=? AND tenant_id=?", (alert_id, tenant_id)).fetchone()
            return dict(row) | {"payload": json.loads(row["payload_json"])}

    def tenant_summary(self, tenant_id: str) -> dict[str, Any]:
        with self._conn() as conn:
            sites = conn.execute("SELECT COUNT(*) AS count FROM sites WHERE tenant_id=?", (tenant_id,)).fetchone()["count"]
            edges = conn.execute("SELECT COUNT(*) AS count FROM edge_machines WHERE tenant_id=?", (tenant_id,)).fetchone()["count"]
            events = conn.execute("SELECT event_type, COUNT(*) AS count FROM edge_events WHERE tenant_id=? GROUP BY event_type", (tenant_id,)).fetchall()
            return {
                "tenant_id": tenant_id,
                "sites": sites,
                "edges": edges,
                "events": {row["event_type"]: row["count"] for row in events},
            }

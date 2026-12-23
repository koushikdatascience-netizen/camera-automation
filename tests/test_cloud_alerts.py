import sqlite3

from cloud_portal.storage import PortalStore


def test_alert_acknowledgement_survives_duplicate_event_delivery(tmp_path):
    store = PortalStore(str(tmp_path / "portal.db"))
    envelope = {
        "schema_version": "edge.event.v1",
        "tenant_id": "tenant-1",
        "site_id": "shop-1",
        "edge_id": "edge-1",
        "event_id": "alert-1",
        "event_type": "SECURITY_OBJECT_ALERT",
        "event_time": "2026-12-23T10:00:00+00:00",
        "store_id": "shop-1",
        "camera_id": "entrance",
        "payload": {"metadata": {"object_label": "security_object"}},
    }
    store.ingest_event(envelope)
    acknowledged = store.acknowledge_alert("tenant-1", "alert-1")
    assert acknowledged and acknowledged["status"] == "ACKNOWLEDGED"

    # Retries must not replace an acknowledged record with a fresh OPEN record.
    store.ingest_event(envelope)
    rows = store.list_alerts("tenant-1")
    assert len(rows) == 1 and rows[0]["status"] == "ACKNOWLEDGED"


def test_existing_event_database_gets_alert_status_columns(tmp_path):
    path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE tenants(id TEXT PRIMARY KEY, name TEXT, created_at TEXT NOT NULL);
        CREATE TABLE sites(id TEXT NOT NULL, tenant_id TEXT NOT NULL, name TEXT, created_at TEXT NOT NULL, PRIMARY KEY(id, tenant_id));
        CREATE TABLE edge_machines(id TEXT NOT NULL, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, last_seen_at TEXT NOT NULL, PRIMARY KEY(id, tenant_id, site_id));
        CREATE TABLE edge_events(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, edge_id TEXT NOT NULL, store_id TEXT, camera_id TEXT, event_type TEXT NOT NULL, event_time TEXT NOT NULL, received_at TEXT NOT NULL, payload_json TEXT NOT NULL);
    """)
    conn.close()

    PortalStore(path)
    conn = sqlite3.connect(path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(edge_events)")}
    conn.close()
    assert {"status", "acknowledged_at"}.issubset(columns)

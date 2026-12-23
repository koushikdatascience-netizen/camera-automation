from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAPKEY_PORTAL_DB", str(tmp_path / "portal.db"))
    monkeypatch.setenv("SNAPKEY_PORTAL_SESSION_SECRET", "test-session-secret-that-is-long-enough")
    monkeypatch.setenv("SNAPKEY_SUPERADMIN_EMAIL", "owner@example.test")
    monkeypatch.setenv("SNAPKEY_SUPERADMIN_PASSWORD", "correct-horse-battery-staple")
    monkeypatch.setenv("SNAPKEY_COOKIE_SECURE", "0")
    import importlib
    import cloud_portal.admin as admin
    import cloud_portal.api as api
    importlib.reload(admin)
    importlib.reload(api)
    admin._init_auth_tables()
    return TestClient(api.app)


def test_multi_shop_settings_and_edge_connection(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    # Tenant data is never available without an authenticated account.
    assert client.get("/portal/v1/tenants/tenant-a/summary").status_code == 401

    login = client.post("/auth/login", json={
        "email": "owner@example.test",
        "password": "correct-horse-battery-staple",
    })
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "super_admin"

    created = client.post("/admin/tenants", json={
        "name": "Retail Group",
        "tenant_id": "tenant-a",
        "shop_name": "Shop One",
        "site_id": "site-1",
        "admin_email": "manager@example.test",
        "temporary_password": "shop-admin-password-123",
    })
    assert created.status_code == 200
    added_shop = client.post("/admin/tenants/tenant-a/sites", json={"site_id": "site-2", "name": "Shop Two"})
    assert added_shop.status_code == 200

    device = client.post("/admin/tenants/tenant-a/sites/site-1/devices", json={"edge_id": "edge-1"})
    assert device.status_code == 200
    token = device.json()["api_token"]
    headers = {"Authorization": f"Bearer {token}"}

    envelope = {
        "schema_version": "edge.event.v1",
        "tenant_id": "tenant-a",
        "site_id": "site-1",
        "edge_id": "edge-1",
        "event_id": "evt-1",
        "event_type": "ATTENDANCE_ENTRY",
        "event_time": "2026-08-28T09:00:00+00:00",
        "store_id": "store-a",
        "camera_id": "cam-1",
        "payload": {"event_id": "evt-1"},
    }
    assert client.post("/edge/v1/events", json=envelope, headers=headers).status_code == 200
    assert client.post("/edge/v1/heartbeat", json={
        "tenant_id": "tenant-a", "site_id": "site-1", "edge_id": "edge-1",
        "status": {
            "state": "ok",
            "cameras": [{
                "camera_id": "entrance-01", "name": "Main Entrance",
                "source_type": "rtsp", "camera_role": "ENTRANCE_EXIT",
                "enabled": True, "online": True, "state": "ONLINE"
            }]
        }
    }, headers=headers).status_code == 200
    device_rows = client.get("/admin/tenants/tenant-a/devices").json()["items"]
    camera_rows = client.get("/portal/v1/tenants/tenant-a/cameras")
    assert camera_rows.status_code == 200
    assert camera_rows.json()["items"][0]["camera_id"] == "entrance-01"
    assert camera_rows.json()["items"][0]["edge_id"] == "edge-1"
    assert "rtsp_url" not in camera_rows.json()["items"][0]
    assert device_rows[0]["last_seen_at"] is not None
    assert client.get("/portal/v1/tenants/tenant-a/summary").json()["events"]["ATTENDANCE_ENTRY"] == 1

    alert_envelope = {
        **envelope,
        "tenant_id": "tenant-a",
        "site_id": "site-1",
        "edge_id": "edge-1",
        "event_id": "alert-1",
        "event_type": "UNKNOWN_INCIDENT",
        "event_time": "2026-08-28T09:05:00+00:00",
        "payload": {"event_id": "alert-1", "event_type": "UNKNOWN_INCIDENT", "metadata": {"attempts": 5}},
    }
    assert client.post("/edge/v1/events", json=alert_envelope, headers=headers).status_code == 200
    alert_list = client.get("/portal/v1/tenants/tenant-a/alerts")
    assert alert_list.status_code == 200 and alert_list.json()["items"][0]["status"] == "OPEN"
    acknowledged = client.post("/portal/v1/tenants/tenant-a/alerts/alert-1/acknowledge")
    assert acknowledged.status_code == 200 and acknowledged.json()["status"] == "ACKNOWLEDGED"
    assert client.get("/portal/v1/tenants/tenant-a/alerts?status=OPEN").json()["items"] == []

    # A credential cannot write events for a different shop.
    envelope["tenant_id"] = "tenant-b"
    assert client.post("/edge/v1/events", json=envelope, headers=headers).status_code == 403

    # Shop admin is confined to its own tenant and cannot create tenants.
    client.post("/auth/logout")
    shop_login = client.post("/auth/login", json={
        "email": "manager@example.test",
        "password": "shop-admin-password-123",
    })
    assert shop_login.status_code == 200
    assert client.get("/portal/v1/tenants/tenant-b/summary").status_code == 403
    assert client.get("/admin/tenants/tenant-b/sites").status_code == 403
    assert client.get("/admin/tenants/tenant-a/sites").json()["items"][1]["id"] == "site-2"
    shop_device = client.post("/admin/tenants/tenant-a/sites/site-2/devices", json={"edge_id": "edge-shop-admin"})
    assert shop_device.status_code == 200
    assert client.get("/admin/tenants/tenant-a/devices").status_code == 200
    assert client.post("/admin/tenants/tenant-b/sites/site-2/devices", json={"edge_id": "edge-forbidden"}).status_code == 403

    worker = client.post("/admin/tenants/tenant-a/workers?site_id=site-2", json={
        "employee_code": "emp-001", "full_name": "Test Worker", "role": "WORKER"
    })
    assert worker.status_code == 200
    assert worker.json()["employee_code"] == "EMP-001"
    assert client.get("/admin/tenants/tenant-a/workers?site_id=site-2").json()["items"][0]["full_name"] == "Test Worker"
    shop_device_token = shop_device.json()["api_token"]
    edge_roster = client.get("/edge/v1/workers", headers={"Authorization": f"Bearer {shop_device_token}"})
    assert edge_roster.status_code == 200 and edge_roster.json()["items"][0]["employee_code"] == "EMP-001"
    frame = bytes([255, 216]) + b"test-jpeg" + bytes([255, 217])
    frame_upload = client.post(
        "/edge/v1/feeds/entrance/frame",
        content=frame,
        headers={"Authorization": f"Bearer {shop_device_token}", "Content-Type": "image/jpeg"},
    )
    assert frame_upload.status_code == 200
    feeds = client.get("/portal/v1/tenants/tenant-a/feeds")
    assert feeds.status_code == 200 and feeds.json()["items"][0]["camera_id"] == "entrance"
    preview = client.get("/portal/v1/tenants/tenant-a/feeds/site-2/entrance/snapshot")
    assert preview.status_code == 200 and preview.content == frame
    assert client.get("/portal/v1/tenants/tenant-b/feeds").status_code == 403
    assert client.patch("/admin/workers/" + worker.json()["id"], json={"active": False}).json()["active"] == 0
    assert client.post("/admin/tenants/tenant-b/workers?site_id=site-2", json={
        "employee_code": "emp-002", "full_name": "Other Tenant Worker", "role": "WORKER"
    }).status_code == 403
    assert client.post("/admin/tenants/tenant-a/sites", json={"site_id": "site-3", "name": "Shop Three"}).status_code == 403
    assert client.post("/admin/tenants", json={
        "name": "Other", "tenant_id": "tenant-b", "shop_name": "Shop Two",
        "site_id": "site-2", "admin_email": "other@example.test",
        "temporary_password": "another-password-123",
    }).status_code == 403
    client.post("/auth/logout")
    client.post("/auth/login", json={"email": "owner@example.test", "password": "correct-horse-battery-staple"})
    credential_id = device.json()["credential_id"]
    assert client.post(f"/admin/devices/{credential_id}/revoke").status_code == 200
    assert client.post("/edge/v1/heartbeat", json={
        "tenant_id": "tenant-a", "site_id": "site-1", "edge_id": "edge-1", "status": {"state": "ok"}
    }, headers=headers).status_code == 401


def test_cloud_portal_issues_signed_license(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from camera_service.licensing import generate_license_keypair
    keys = generate_license_keypair()
    monkeypatch.setenv("SNAPKEY_LICENSE_PRIVATE_KEY", keys["private_key"])
    client.post("/auth/login", json={
        "email": "owner@example.test",
        "password": "correct-horse-battery-staple",
    })
    response = client.post("/portal/v1/licenses/issue", json={
        "tenant_id": "tenant-a", "site_id": "site-1", "edge_id": "edge-1",
        "machine_code": "ABC", "max_cameras": 3,
        "features": ["tracking", "cloud_sync"], "days": 30, "grace_days": 7,
    })
    assert response.status_code == 200
    data = response.json()
    assert data["license"]["max_cameras"] == 3 and data["signature"]


def test_settings_page_and_health(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    assert client.get("/health").status_code == 200
    page = client.get("/portal/settings")
    assert page.status_code == 200
    assert "SNAPKEY" in page.text and "Connect a Windows EXE" in page.text
    assert client.get("/portal/dashboard").status_code == 401
    assert client.get("/portal/workers").status_code == 200
    assert client.get("/portal/alerts").status_code == 200
    assert client.get("/portal/live").status_code == 200
    assert client.get("/portal/cameras").status_code == 401
    client.post("/auth/login", json={"email": "owner@example.test", "password": "correct-horse-battery-staple"})
    assert client.get("/portal/dashboard").status_code == 200
    assert client.get("/portal/cameras").status_code == 200
    assert "All shop cameras" in client.get("/portal/cameras").text
    assert "Latest events" not in page.text
    assert client.get("/portal").status_code == 200

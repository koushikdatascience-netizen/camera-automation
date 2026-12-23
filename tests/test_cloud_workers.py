from camera_service.models import PersonnelCreate, PersonnelRole
from camera_service.storage import SQLiteStore


def test_cloud_worker_upsert_preserves_local_face_profile(tmp_path):
    store = SQLiteStore(str(tmp_path / "edge.db"))
    local = store.create_person(PersonnelCreate(
        employee_code="emp-001",
        full_name="Old Local Name",
        role=PersonnelRole.WORKER,
    ))
    face = store.add_face(local["id"], [0.1, 0.2, 0.3], 0.91, "local-face.jpg")

    synced = store.sync_cloud_workers([{
        "id": "cloud-worker-123",
        "employee_code": "EMP-001",
        "full_name": "Updated Cloud Name",
        "role": "MANAGER",
        "active": True,
        "updated_at": "2026-12-23T10:00:00+00:00",
    }])

    assert synced == 1
    updated = store.get_person(local["id"])
    assert updated["full_name"] == "Updated Cloud Name"
    assert updated["role"] == "MANAGER"
    assert updated["active"] == 1
    assert store.get_face(local["id"], face["id"]) is not None


def test_cloud_worker_sync_adds_and_deactivates_roster_entries(tmp_path):
    store = SQLiteStore(str(tmp_path / "edge.db"))
    synced = store.sync_cloud_workers([
        {
            "id": "cloud-worker-456",
            "employee_code": "EMP-002",
            "full_name": "New Worker",
            "role": "WORKER",
            "active": True,
        },
        {
            "id": "cloud-worker-789",
            "employee_code": "EMP-003",
            "full_name": "Former Worker",
            "role": "WORKER",
            "active": False,
        },
    ])

    assert synced == 2
    active = store.get_person("cloud-worker-456")
    former = store.get_person("cloud-worker-789")
    assert active["employee_code"] == "EMP-002" and active["active"] == 1
    assert former["active"] == 0

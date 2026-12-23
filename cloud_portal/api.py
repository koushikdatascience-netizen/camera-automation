from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from camera_service.licensing import sign_license_payload
from cloud_portal.storage import PortalStore
from cloud_portal.admin import router as admin_router, current_user, authenticate_edge

store = PortalStore(os.getenv("SNAPKEY_PORTAL_DB", "data/cloud_portal.db"))
app = FastAPI(title="SnapKey Vision AI Portal")
app.include_router(admin_router)


class LicenseIssueRequest(BaseModel):
    tenant_id: str
    site_id: str
    edge_id: str
    machine_code: str
    plan: str = "professional"
    max_cameras: int = 7
    features: list[str] = Field(default_factory=lambda: ["tracking", "attendance", "face_recognition", "unknown_detection", "cloud_sync", "alerts", "evidence_clips"])
    days: int = 30
    grace_days: int = 7


@app.get("/health")
def health():
    return {"status": "ok", "service": "snapkey-portal"}


@app.get("/", include_in_schema=False)
@app.get("/portal", include_in_schema=False)
def portal_home():
    return RedirectResponse("/portal/settings")


@app.post("/edge/v1/events")
def ingest_edge_event(envelope: dict[str, Any], authorization: str | None = Header(default=None)):
    scope = authenticate_edge(authorization)
    required = ["schema_version", "tenant_id", "site_id", "edge_id", "event_id", "event_type", "event_time", "payload"]
    missing = [key for key in required if not envelope.get(key)]
    if missing:
        raise HTTPException(400, {"missing": missing})
    if envelope["schema_version"] != "edge.event.v1":
        raise HTTPException(400, "Unsupported event schema")
    for key in ("tenant_id", "site_id", "edge_id"):
        if envelope[key] != scope[key]:
            raise HTTPException(403, "Device identity does not match its assigned shop.")
    return store.ingest_event(envelope)


@app.get("/portal/v1/tenants/{tenant_id}/summary")
def tenant_summary(tenant_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    return store.tenant_summary(tenant_id)


@app.get("/portal/v1/tenants/{tenant_id}/events")
def tenant_events(tenant_id: str, site_id: str | None = None, event_type: str | None = None, limit: int = 100, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    return {"items": store.list_events(tenant_id, site_id=site_id, event_type=event_type, limit=limit)}


@app.post("/portal/v1/licenses/issue")
def issue_license(request: LicenseIssueRequest, user=Depends(current_user)):
    if user["role"] != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    private_key = os.getenv("SNAPKEY_LICENSE_PRIVATE_KEY", "").strip()
    if not private_key:
        raise HTTPException(500, "SNAPKEY_LICENSE_PRIVATE_KEY is required to issue licenses")
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=max(1, request.days))
    grace = expires + timedelta(days=max(0, request.grace_days))
    payload = {
        "tenant_id": request.tenant_id,
        "site_id": request.site_id,
        "edge_id": request.edge_id,
        "machine_code": request.machine_code,
        "plan": request.plan,
        "max_cameras": max(1, request.max_cameras),
        "features": sorted({feature.strip().lower() for feature in request.features if feature.strip()}),
        "issued_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "grace_until": grace.isoformat(),
    }
    return {"license": payload, "signature": sign_license_payload(payload, private_key)}

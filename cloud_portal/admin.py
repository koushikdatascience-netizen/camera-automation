from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter()
def _db_path() -> str:
    return os.getenv("SNAPKEY_PORTAL_DB", "data/cloud_portal.db")
SESSION_SECRET = os.getenv("SNAPKEY_PORTAL_SESSION_SECRET", "").strip()


def _db():
    conn = sqlite3.connect(_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _init_auth_tables():
    os.makedirs(os.path.dirname(_db_path()) or ".", exist_ok=True)
    with _db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS portal_users(
          id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('super_admin','shop_admin')),
          tenant_id TEXT, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS edge_credentials(
          id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, tenant_id TEXT NOT NULL,
          site_id TEXT NOT NULL, edge_id TEXT NOT NULL, created_at TEXT NOT NULL,
          revoked INTEGER NOT NULL DEFAULT 0, last_seen_at TEXT
        );
        CREATE TABLE IF NOT EXISTS edge_cameras(
          tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, edge_id TEXT NOT NULL,
          camera_id TEXT NOT NULL, name TEXT NOT NULL, source_type TEXT NOT NULL,
          camera_role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
          online INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'UNKNOWN',
          last_seen_at TEXT NOT NULL,
          PRIMARY KEY(tenant_id,site_id,edge_id,camera_id)
        );
        CREATE TABLE IF NOT EXISTS portal_workers(
          id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL,
          employee_code TEXT NOT NULL, full_name TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'WORKER',
          active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(tenant_id, employee_code)
        );
        CREATE INDEX IF NOT EXISTS idx_portal_workers_scope ON portal_workers(tenant_id,site_id,active);
        CREATE INDEX IF NOT EXISTS idx_edge_credentials_scope ON edge_credentials(tenant_id,site_id,edge_id);
        """)
        email = os.getenv("SNAPKEY_SUPERADMIN_EMAIL", "").strip().lower()
        password = os.getenv("SNAPKEY_SUPERADMIN_PASSWORD", "")
        if email and password:
            existing = conn.execute("SELECT id FROM portal_users WHERE email=?", (email,)).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO portal_users VALUES(?,?,?,?,?,?,?)",
                    (secrets.token_hex(16), email, _password_hash(password), "super_admin", None, 1, _now())
                )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return base64.urlsafe_b64encode(salt + digest).decode()


def _password_ok(password: str, encoded: str) -> bool:
    try:
        raw = base64.urlsafe_b64decode(encoded.encode())
        return hmac.compare_digest(raw[16:], hashlib.pbkdf2_hmac("sha256", password.encode(), raw[:16], 310000))
    except Exception:
        return False


def _session_token(user: dict[str, Any]) -> str:
    if len(SESSION_SECRET) < 32:
        raise HTTPException(503, "Configure SNAPKEY_PORTAL_SESSION_SECRET with at least 32 characters.")
    payload = base64.urlsafe_b64encode(json.dumps({
        "sub": user["id"], "role": user["role"], "tenant_id": user["tenant_id"],
        "exp": int(time.time()) + 8 * 60 * 60
    }, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + signature


def _decode_session(token: str | None) -> dict[str, Any]:
    if not token or len(SESSION_SECRET) < 32:
        raise HTTPException(401, "Please sign in.")
    try:
        payload, signature = token.rsplit(".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if int(data["exp"]) < int(time.time()):
            raise ValueError("expired")
        return data
    except Exception:
        raise HTTPException(401, "Session expired. Please sign in.")


def current_user(session: str | None = Cookie(default=None, alias="snapkey_session")):
    data = _decode_session(session)
    with _db() as conn:
        row = conn.execute("SELECT id,email,role,tenant_id,active FROM portal_users WHERE id=?", (data["sub"],)).fetchone()
    if not row or not row["active"]:
        raise HTTPException(401, "Account is inactive.")
    return dict(row)


def super_admin(user=Depends(current_user)):
    if user["role"] != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    return user


def authenticate_edge(authorization: str | None) -> dict[str, str]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing edge bearer token.")
    token = authorization[7:].strip()
    digest = hashlib.sha256(token.encode()).hexdigest()
    with _db() as conn:
        row = conn.execute(
            "SELECT tenant_id,site_id,edge_id FROM edge_credentials WHERE token_hash=? AND revoked=0",
            (digest,)
        ).fetchone()
        if row:
            conn.execute("UPDATE edge_credentials SET last_seen_at=? WHERE token_hash=?", (_now(), digest))
            return dict(row)
    raise HTTPException(401, "Invalid or revoked edge credential.")


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=1, max_length=256)


class TenantCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    tenant_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    shop_name: str = Field(min_length=2, max_length=120)
    site_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    admin_email: str = Field(min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    temporary_password: str = Field(min_length=12, max_length=256)


class SiteCreate(BaseModel):
    site_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)


class DeviceCreate(BaseModel):
    edge_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class WorkerCreate(BaseModel):
    employee_code: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    full_name: str = Field(min_length=2, max_length=128)
    role: str = Field(default="WORKER", pattern=r"^(OWNER|MANAGER|WORKER)$")


class WorkerPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=128)
    role: str | None = Field(default=None, pattern=r"^(OWNER|MANAGER|WORKER)$")
    active: bool | None = None


@router.on_event("startup")
def startup_auth():
    _init_auth_tables()


@router.post("/auth/login")
def login(body: LoginRequest, response: Response):
    with _db() as conn:
        row = conn.execute("SELECT * FROM portal_users WHERE email=? AND active=1", (body.email.lower(),)).fetchone()
    if not row or not _password_ok(body.password, row["password_hash"]):
        raise HTTPException(401, "Email or password is incorrect.")
    token = _session_token(dict(row))
    response.set_cookie("snapkey_session", token, httponly=True, secure=os.getenv("SNAPKEY_COOKIE_SECURE", "1") == "1", samesite="lax", max_age=28800, path="/")
    return {"ok": True, "user": {"email": row["email"], "role": row["role"], "tenant_id": row["tenant_id"]}}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie("snapkey_session", path="/")
    return {"ok": True}


@router.get("/auth/me")
def who_am_i(user=Depends(current_user)):
    return {"email": user["email"], "role": user["role"], "tenant_id": user["tenant_id"]}


@router.get("/admin/tenants")
def tenants(user=Depends(super_admin)):
    with _db() as conn:
        rows = conn.execute("SELECT id,name,created_at FROM tenants ORDER BY created_at DESC").fetchall()
        sites = conn.execute("SELECT tenant_id,COUNT(*) AS count FROM sites GROUP BY tenant_id").fetchall()
    counts = {r["tenant_id"]: r["count"] for r in sites}
    return {"items": [dict(r) | {"site_count": counts.get(r["id"], 0)} for r in rows]}


@router.post("/admin/tenants")
def create_tenant(body: TenantCreate, user=Depends(super_admin)):
    now = _now()
    with _db() as conn:
        if conn.execute("SELECT 1 FROM tenants WHERE id=?", (body.tenant_id,)).fetchone():
            raise HTTPException(409, "Tenant ID already exists.")
        if conn.execute("SELECT 1 FROM sites WHERE id=? AND tenant_id=?", (body.site_id, body.tenant_id)).fetchone():
            raise HTTPException(409, "Shop ID already exists for this tenant.")
        if conn.execute("SELECT 1 FROM portal_users WHERE email=?", (body.admin_email.lower(),)).fetchone():
            raise HTTPException(409, "Admin email already exists.")
        conn.execute("INSERT INTO tenants(id,name,created_at) VALUES(?,?,?)", (body.tenant_id, body.name, now))
        conn.execute("INSERT INTO sites(id,tenant_id,name,created_at) VALUES(?,?,?,?)", (body.site_id, body.tenant_id, body.shop_name, now))
        conn.execute(
            "INSERT INTO portal_users VALUES(?,?,?,?,?,?,?)",
            (secrets.token_hex(16), body.admin_email.lower(), _password_hash(body.temporary_password), "shop_admin", body.tenant_id, 1, now)
        )
    return {"ok": True, "tenant_id": body.tenant_id, "site_id": body.site_id}


@router.post("/admin/tenants/{tenant_id}/sites")
def create_site(tenant_id: str, body: SiteCreate, user=Depends(super_admin)):
    now = _now()
    with _db() as conn:
        if not conn.execute("SELECT 1 FROM tenants WHERE id=?", (tenant_id,)).fetchone():
            raise HTTPException(404, "Tenant not found.")
        if conn.execute("SELECT 1 FROM sites WHERE id=? AND tenant_id=?", (body.site_id, tenant_id)).fetchone():
            raise HTTPException(409, "Shop ID already exists for this tenant.")
        conn.execute("INSERT INTO sites(id,tenant_id,name,created_at) VALUES(?,?,?,?)", (body.site_id, tenant_id, body.name, now))
    return {"ok": True, "tenant_id": tenant_id, "site_id": body.site_id}


@router.get("/admin/tenants/{tenant_id}/sites")
def list_sites(tenant_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    with _db() as conn:
        rows = conn.execute("SELECT id,name FROM sites WHERE tenant_id=? ORDER BY name", (tenant_id,)).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/admin/tenants/{tenant_id}/devices")
def list_devices(tenant_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    with _db() as conn:
        rows = conn.execute(
            "SELECT id,site_id,edge_id,created_at,revoked,last_seen_at FROM edge_credentials WHERE tenant_id=? ORDER BY created_at DESC",
            (tenant_id,)
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/admin/tenants/{tenant_id}/sites/{site_id}/devices")
def provision_device(tenant_id: str, site_id: str, body: DeviceCreate, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    token = secrets.token_urlsafe(36)
    credential_id = secrets.token_hex(12)
    with _db() as conn:
        if not conn.execute("SELECT 1 FROM sites WHERE id=? AND tenant_id=?", (site_id, tenant_id)).fetchone():
            raise HTTPException(404, "Shop not found.")
        conn.execute(
            "INSERT INTO edge_credentials(id,token_hash,tenant_id,site_id,edge_id,created_at) VALUES(?,?,?,?,?,?)",
            (credential_id, hashlib.sha256(token.encode()).hexdigest(), tenant_id, site_id, body.edge_id, _now())
        )
    # The raw token is returned once only. Store it securely in the local EXE configuration.
    return {"credential_id": credential_id, "edge_id": body.edge_id, "tenant_id": tenant_id, "site_id": site_id, "api_token": token}


@router.post("/edge/v1/heartbeat")
def edge_heartbeat(payload: dict[str, Any], authorization: str | None = Header(default=None)):
    scope = authenticate_edge(authorization)
    for key in ("tenant_id", "site_id", "edge_id"):
        if not payload.get(key):
            raise HTTPException(400, f"Missing {key}.")
        if scope and payload[key] != scope[key]:
            raise HTTPException(403, "Device identity does not match its assigned shop.")
    now = _now()
    with _db() as conn:
        conn.execute("INSERT OR IGNORE INTO tenants(id,name,created_at) VALUES(?,?,?)", (payload["tenant_id"], payload["tenant_id"], now))
        conn.execute("INSERT OR IGNORE INTO sites(id,tenant_id,name,created_at) VALUES(?,?,?,?)", (payload["site_id"], payload["tenant_id"], payload["site_id"], now))
        conn.execute("INSERT INTO edge_machines(id,tenant_id,site_id,last_seen_at) VALUES(?,?,?,?) ON CONFLICT(id,tenant_id,site_id) DO UPDATE SET last_seen_at=excluded.last_seen_at", (payload["edge_id"], payload["tenant_id"], payload["site_id"], now))
        conn.execute(
            "UPDATE edge_credentials SET last_seen_at=? WHERE tenant_id=? AND site_id=? AND edge_id=? AND revoked=0",
            (now, payload["tenant_id"], payload["site_id"], payload["edge_id"])
        );
        camera_items = (payload.get("status") or {}).get("cameras")
        if isinstance(camera_items, list):
            conn.execute(
                "DELETE FROM edge_cameras WHERE tenant_id=? AND site_id=? AND edge_id=?",
                (payload["tenant_id"], payload["site_id"], payload["edge_id"]),
            )
            accepted = []
            for item in camera_items[:256]:
                if not isinstance(item, dict):
                    continue
                camera_id = str(item.get("camera_id") or "").strip()[:128]
                if not camera_id:
                    continue
                accepted.append((
                    payload["tenant_id"], payload["site_id"], payload["edge_id"], camera_id,
                    str(item.get("name") or camera_id)[:128],
                    str(item.get("source_type") or "unknown")[:32],
                    str(item.get("camera_role") or "GENERAL")[:32],
                    1 if item.get("enabled", True) else 0,
                    1 if item.get("online", False) else 0,
                    str(item.get("state") or "UNKNOWN")[:32],
                    now,
                ))
            if accepted:
                conn.executemany(
                    """INSERT INTO edge_cameras(
                        tenant_id,site_id,edge_id,camera_id,name,source_type,camera_role,
                        enabled,online,state,last_seen_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    accepted,
                )
    return {"ok": True, "received_at": now}


@router.post("/admin/devices/{credential_id}/revoke")
def revoke_device(credential_id: str, user=Depends(current_user)):
    with _db() as conn:
        if user["role"] == "super_admin":
            cur = conn.execute("UPDATE edge_credentials SET revoked=1 WHERE id=?", (credential_id,))
        else:
            cur = conn.execute("UPDATE edge_credentials SET revoked=1 WHERE id=? AND tenant_id=?", (credential_id, user["tenant_id"]))
        if cur.rowcount == 0:
            raise HTTPException(404, "Device credential not found.")
    return {"ok": True}


def _check_tenant_access(tenant_id: str, user: dict[str, Any]) -> None:
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")


@router.get("/admin/tenants/{tenant_id}/workers")
def list_workers(tenant_id: str, site_id: str | None = None, user=Depends(current_user)):
    _check_tenant_access(tenant_id, user)
    query = "SELECT id,tenant_id,site_id,employee_code,full_name,role,active,created_at,updated_at FROM portal_workers WHERE tenant_id=?"
    args: list[Any] = [tenant_id]
    if site_id:
        query += " AND site_id=?"
        args.append(site_id)
    query += " ORDER BY full_name"
    with _db() as conn:
        rows = conn.execute(query, args).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.post("/admin/tenants/{tenant_id}/workers")
def create_worker(tenant_id: str, body: WorkerCreate, site_id: str, user=Depends(current_user)):
    _check_tenant_access(tenant_id, user)
    now = _now()
    worker_id = secrets.token_hex(16)
    with _db() as conn:
        if not conn.execute("SELECT 1 FROM sites WHERE id=? AND tenant_id=?", (site_id, tenant_id)).fetchone():
            raise HTTPException(404, "Shop not found.")
        normalized_code = body.employee_code.strip().upper()
        if conn.execute("SELECT 1 FROM portal_workers WHERE tenant_id=? AND employee_code=?", (tenant_id, normalized_code)).fetchone():
            raise HTTPException(409, "Employee code already exists for this tenant.")
        conn.execute(
            "INSERT INTO portal_workers(id,tenant_id,site_id,employee_code,full_name,role,active,created_at,updated_at) VALUES(?,?,?,?,?,?,1,?,?)",
            (worker_id, tenant_id, site_id, normalized_code, body.full_name.strip(), body.role, now, now)
        )
        row = conn.execute("SELECT id,tenant_id,site_id,employee_code,full_name,role,active,created_at,updated_at FROM portal_workers WHERE id=?", (worker_id,)).fetchone()
    return dict(row)


@router.patch("/admin/workers/{worker_id}")
def update_worker(worker_id: str, body: WorkerPatch, user=Depends(current_user)):
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(400, "No worker changes supplied.")
    with _db() as conn:
        row = conn.execute("SELECT tenant_id FROM portal_workers WHERE id=?", (worker_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Worker not found.")
        _check_tenant_access(row["tenant_id"], user)
        changes["updated_at"] = _now()
        conn.execute(
            "UPDATE portal_workers SET " + ",".join(f"{key}=?" for key in changes) + " WHERE id=?",
            tuple(int(value) if key == "active" else value for key, value in changes.items()) + (worker_id,)
        )
        updated = conn.execute("SELECT id,tenant_id,site_id,employee_code,full_name,role,active,created_at,updated_at FROM portal_workers WHERE id=?", (worker_id,)).fetchone()
    return dict(updated)


@router.get("/portal/live", response_class=HTMLResponse)
def live_feeds_page():
    return HTMLResponse(LIVE_FEEDS_HTML)


LIVE_FEEDS_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SnapKey | Live Feeds</title>
<style>
:root{font-family:Inter,Segoe UI,Arial,sans-serif;color:#17243a;background:#f4f7fb;--line:#e4eaf2;--muted:#718096;--blue:#2563eb}
*{box-sizing:border-box}body{margin:0}header{background:#fff;border-bottom:1px solid var(--line);padding:18px 24px;display:flex;justify-content:space-between;align-items:center;gap:12px}
main{max-width:1200px;margin:28px auto;padding:0 18px}.muted{color:var(--muted);font-size:13px}.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;margin:16px 0}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.filters{display:grid;grid-template-columns:1fr 1fr auto;gap:14px}
label{display:block;font-size:12px;font-weight:700;margin:0 0 6px;color:#526176}input,select{width:100%;height:42px;border:1px solid #cbd5e1;border-radius:8px;padding:0 11px;font:inherit}
button{border:0;border-radius:8px;padding:10px 14px;background:var(--blue);color:white;font-weight:700;cursor:pointer}.secondary{background:#edf2f8;color:#24344d}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.feed{padding:0;overflow:hidden}.feed-head{padding:14px 16px;display:flex;justify-content:space-between;gap:10px}.feed img{display:block;width:100%;aspect-ratio:16/9;object-fit:contain;background:#101827}.pill{font-size:12px;font-weight:700;color:#166534}.offline{color:#b45309}.hidden{display:none}
@media(max-width:760px){.grid,.filters{grid-template-columns:1fr}}
</style></head><body>
<header><div><b>SNAPKEY VISION AI</b><div class="muted">Live camera previews</div></div><nav class="row"><a href="/portal/settings">Settings</a><a href="/portal/cameras">Cameras</a><a href="/portal/workers">Workers</a><a href="/portal/alerts">Alerts</a><a href="/portal/dashboard">Activity</a><button id="logout" class="secondary hidden" onclick="logout()">Sign out</button></nav></header>
<main><h1>Live Feeds</h1><p class="muted">Secure, low-bandwidth previews relayed outbound from each Windows EXE. The cloud keeps only the latest frame in memory; it does not record video.</p>
<section id="login" class="card"><h2>Sign in</h2><div class="filters"><div><label>Email</label><input id="email" type="email" autocomplete="username"></div><div><label>Password</label><input id="password" type="password" autocomplete="current-password"></div></div><p style="margin-top:14px"><button onclick="login()">Sign in</button></p><p id="error" class="muted"></p></section>
<section id="app" class="hidden"><div class="card"><div class="filters"><div><label>Tenant ID</label><input id="tenant" placeholder="tenant_001"></div><div><label>Shop</label><select id="site"><option value="">All shops</option></select></div><div><label>&nbsp;</label><button onclick="loadFeeds()">Refresh feeds</button></div></div><p id="feed-status" class="muted" style="margin-top:12px">Waiting for camera devices…</p></div><div id="feeds" class="grid"></div></section>
</main>
<script>
const $=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Request failed');return d}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function login(){try{await api('/auth/login',{method:'POST',body:JSON.stringify({email:$('email').value,password:$('password').value})});await load()}catch(e){$('error').textContent=e.message}}
async function logout(){await api('/auth/logout',{method:'POST'});location.reload()}
async function load(){try{const me=await api('/auth/me');$('login').classList.add('hidden');$('app').classList.remove('hidden');$('logout').classList.remove('hidden');if(me.role!=='super_admin'){$('tenant').value=me.tenant_id;$('tenant').readOnly=true}await loadSites();await loadFeeds()}catch(e){$('login').classList.remove('hidden');$('error').textContent=e.message}}
async function loadSites(){const tenant=$('tenant').value.trim();if(!tenant)return;const d=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/sites');$('site').innerHTML='<option value="">All shops</option>'+d.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+'</option>').join('')}
async function loadFeeds(){const tenant=$('tenant').value.trim();if(!tenant)return;try{const d=await api('/portal/v1/tenants/'+encodeURIComponent(tenant)+'/feeds');const items=d.items.filter(x=>!$('site').value||x.site_id===$('site').value);$('feed-status').textContent=items.length?items.length+' camera feed(s) found. Previews refresh approximately once per second.':'No camera frames have reached the cloud yet. Check that the EXE is running, cloud sync is enabled, live_feed.enabled is true in its local config, and the camera is online.';$('feeds').innerHTML=items.length?items.map(x=>{const src='/portal/v1/tenants/'+encodeURIComponent(tenant)+'/feeds/'+encodeURIComponent(x.site_id)+'/'+encodeURIComponent(x.camera_id)+'/snapshot';return '<article class="card feed"><div class="feed-head"><div><b>'+esc(x.camera_id)+'</b><div class="muted">Shop '+esc(x.site_id)+' · Device '+esc(x.edge_id)+'</div></div><span class="pill '+(x.online?'':'offline')+'">'+(x.online?'LIVE':'STALE')+'</span></div><img class="feed-image" data-src="'+src+'" alt="Camera preview for '+esc(x.camera_id)+'"></article>'}).join(''):'';refreshFrames()}catch(e){$('feed-status').textContent=e.message}}
function refreshFrames(){document.querySelectorAll('.feed-image').forEach(img=>{img.src=img.dataset.src+'?t='+Date.now()})}
setInterval(refreshFrames,1500);
setInterval(loadFeeds,10000);
load();
</script></body></html>"""


@router.get("/portal/alerts", response_class=HTMLResponse)
def alerts_page():
    return HTMLResponse(ALERTS_HTML)


ALERTS_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SnapKey | Alerts</title>
<style>
:root{font-family:Inter,Segoe UI,Arial,sans-serif;color:#17243a;background:#f4f7fb;--line:#e4eaf2;--muted:#718096;--blue:#2563eb}
*{box-sizing:border-box}body{margin:0}header{background:#fff;border-bottom:1px solid var(--line);padding:18px 24px;display:flex;justify-content:space-between;align-items:center;gap:12px}
main{max-width:1180px;margin:28px auto;padding:0 18px}.muted{color:var(--muted);font-size:13px}.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:22px;margin:16px 0}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}label{display:block;font-size:12px;font-weight:700;margin:0 0 6px;color:#526176}
input,select{width:100%;height:42px;border:1px solid #cbd5e1;border-radius:8px;padding:0 11px;font:inherit}
button{border:0;border-radius:8px;padding:10px 14px;background:var(--blue);color:white;font-weight:700;cursor:pointer}.secondary{background:#edf2f8;color:#24344d}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}table{width:100%;border-collapse:collapse;min-width:760px}td,th{text-align:left;padding:12px;border-bottom:1px solid var(--line);font-size:13px;vertical-align:top}th{color:var(--muted);font-size:11px;text-transform:uppercase}
.tablewrap{overflow:auto}.status{font-weight:700}.open{color:#b45309}.ack{color:#15803d}.hidden{display:none}
@media(max-width:720px){.grid{grid-template-columns:1fr}}
</style></head><body>
<header><div><b>SNAPKEY VISION AI</b><div class="muted">Alerts centre</div></div><nav class="row"><a href="/portal/settings">Settings</a><a href="/portal/workers">Workers</a><a href="/portal/live">Live Feeds</a><a href="/portal/dashboard">Activity</a><button id="logout" class="secondary hidden" onclick="logout()">Sign out</button></nav></header>
<main><h1>Alerts & incidents</h1><p class="muted">Review alert events received from shop devices. Acknowledgement records that a manager has reviewed an item; it does not delete the event or local evidence.</p>
<section id="login" class="card"><h2>Sign in</h2><div class="grid"><div><label>Email</label><input id="email" type="email" autocomplete="username"></div><div><label>Password</label><input id="password" type="password" autocomplete="current-password"></div></div><p style="margin-top:14px"><button onclick="login()">Sign in</button></p><p id="error" class="muted"></p></section>
<section id="app" class="hidden">
<div class="card"><div class="grid"><div><label>Tenant ID</label><input id="tenant" placeholder="tenant_001"></div><div><label>Shop</label><select id="site"><option value="">All shops</option></select></div><div><label>Status</label><select id="status"><option value="">All statuses</option><option value="OPEN">Open</option><option value="ACKNOWLEDGED">Acknowledged</option></select></div></div><p style="margin-top:14px"><button onclick="loadAlerts()">Apply filters</button></p></div>
<div class="card"><div class="row"><h2>Alert history</h2><span id="count" class="muted"></span><button class="secondary" onclick="loadAlerts()">Refresh</button></div><div class="tablewrap"><div id="alerts" class="muted">Loading alerts…</div></div></div>
</section></main>
<script>
const $=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Request failed');return d}
function esc(s){return String(s??'-').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function login(){try{await api('/auth/login',{method:'POST',body:JSON.stringify({email:$('email').value,password:$('password').value})});await load()}catch(e){$('error').textContent=e.message}}
async function logout(){await api('/auth/logout',{method:'POST'});location.reload()}
async function load(){try{const me=await api('/auth/me');$('login').classList.add('hidden');$('app').classList.remove('hidden');$('logout').classList.remove('hidden');if(me.role!=='super_admin'){$('tenant').value=me.tenant_id;$('tenant').readOnly=true}await loadSites();await loadAlerts()}catch(e){$('login').classList.remove('hidden');$('error').textContent=e.message}}
async function loadSites(){const tenant=$('tenant').value.trim();if(!tenant)return;const d=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/sites');$('site').innerHTML='<option value="">All shops</option>'+d.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+'</option>').join('')}
async function loadAlerts(){const tenant=$('tenant').value.trim();if(!tenant){$('alerts').textContent='Enter a tenant ID.';return}try{const q=new URLSearchParams({limit:'200'});if($('site').value)q.set('site_id',$('site').value);if($('status').value)q.set('status',$('status').value);const d=await api('/portal/v1/tenants/'+encodeURIComponent(tenant)+'/alerts?'+q);$('count').textContent=d.items.length+' record(s)';$('alerts').innerHTML=d.items.length?'<table><tr><th>Time</th><th>Alert</th><th>Shop / camera</th><th>Details</th><th>Status</th><th>Action</th></tr>'+d.items.map(x=>{const meta=(x.payload&&x.payload.payload&&x.payload.payload.metadata)||{};const detail=meta.object_label||meta.description||meta.person_count||meta.attempts||'';return '<tr><td>'+esc(x.event_time)+'</td><td><b>'+esc(x.event_type)+'</b></td><td>'+esc(x.site_id)+' / '+esc(x.camera_id)+'</td><td>'+esc(detail)+'</td><td class="status '+(x.status==='ACKNOWLEDGED'?'ack':'open')+'">'+esc(x.status)+'</td><td>'+(x.status==='OPEN'?'<button class="secondary" onclick="acknowledge(&quot;'+esc(x.id)+'&quot;)">Acknowledge</button>':'—')+'</td></tr>'}).join('')+'</table>':'No alert events match these filters.'}catch(e){$('alerts').textContent=e.message}}
async function acknowledge(id){try{await api('/portal/v1/tenants/'+encodeURIComponent($('tenant').value.trim())+'/alerts/'+encodeURIComponent(id)+'/acknowledge',{method:'POST'});await loadAlerts()}catch(e){$('error').textContent=e.message}}
load();
</script></body></html>"""


@router.get("/portal/workers", response_class=HTMLResponse)
def workers_page():
    return HTMLResponse(WORKERS_HTML)


WORKERS_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SnapKey | Workers</title>
<style>
:root{font-family:Inter,Segoe UI,Arial,sans-serif;color:#17243a;background:#f4f7fb;--line:#e4eaf2;--muted:#718096;--blue:#2563eb}
*{box-sizing:border-box}body{margin:0}header{background:#fff;border-bottom:1px solid var(--line);padding:18px 24px;display:flex;justify-content:space-between;align-items:center;gap:12px}
main{max-width:1100px;margin:28px auto;padding:0 18px}.muted{color:var(--muted);font-size:13px}.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:22px;margin:16px 0}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}label{display:block;font-size:12px;font-weight:700;margin:0 0 6px;color:#526176}
input,select{width:100%;height:42px;border:1px solid #cbd5e1;border-radius:8px;padding:0 11px;font:inherit}
button{border:0;border-radius:8px;padding:11px 16px;background:var(--blue);color:white;font-weight:700;cursor:pointer}.secondary{background:#edf2f8;color:#24344d}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:12px;border-bottom:1px solid var(--line);font-size:13px}th{color:var(--muted);font-size:11px;text-transform:uppercase}
.hidden{display:none}.notice{padding:12px;border-radius:9px;background:#eff6ff;color:#1e40af;font-size:13px}
@media(max-width:680px){.grid{grid-template-columns:1fr}}
</style></head><body>
<header><div><b>SNAPKEY VISION AI</b><div class="muted">Worker directory</div></div><nav class="row"><a href="/portal/settings">Settings</a><a href="/portal/alerts">Alerts</a><a href="/portal/live">Live Feeds</a><a href="/portal/dashboard">Activity</a><button id="logout" class="secondary hidden" onclick="logout()">Sign out</button></nav></header>
<main><h1>Workers</h1><p class="muted">Maintain the employee roster for each shop. Only basic worker details are stored in the cloud; biometric enrollment remains on the local device.</p>
<section id="login" class="card"><h2>Sign in</h2><div class="grid"><div><label>Email</label><input id="email" type="email" autocomplete="username"></div><div><label>Password</label><input id="password" type="password" autocomplete="current-password"></div></div><p style="margin-top:14px"><button onclick="login()">Sign in</button></p><p id="error" class="muted"></p></section>
<section id="app" class="hidden">
<div class="card"><div class="grid"><div><label>Tenant ID</label><input id="tenant" placeholder="tenant_001" onchange="loadSites()"></div><div><label>Shop</label><select id="site" onchange="loadWorkers()"><option value="">Select a shop</option></select></div></div></div>
<div class="card"><h2>Add worker</h2><div class="grid">
<div><label>Employee code</label><input id="code" maxlength="64" placeholder="EMP-001"></div><div><label>Full name</label><input id="name" maxlength="128" placeholder="Worker full name"></div>
<div><label>Role</label><select id="role"><option value="WORKER">Worker</option><option value="MANAGER">Manager</option><option value="OWNER">Owner</option></select></div></div>
<p style="margin-top:14px"><button onclick="addWorker()">Add worker</button></p><p id="notice" class="notice hidden"></p><p id="worker-error" class="muted"></p></div>
<div class="card"><div class="row"><h2>Worker roster</h2><button class="secondary" onclick="loadWorkers()">Refresh</button></div><div id="workers" class="muted">Select a shop to view its workers.</div></div>
</section></main>
<script>
const $=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Request failed');return d}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function login(){try{await api('/auth/login',{method:'POST',body:JSON.stringify({email:$('email').value,password:$('password').value})});await load()}catch(e){$('error').textContent=e.message}}
async function logout(){await api('/auth/logout',{method:'POST'});location.reload()}
async function load(){try{const me=await api('/auth/me');$('login').classList.add('hidden');$('app').classList.remove('hidden');$('logout').classList.remove('hidden');if(me.role!=='super_admin'){$('tenant').value=me.tenant_id;$('tenant').readOnly=true}await loadSites()}catch(e){$('login').classList.remove('hidden');$('error').textContent=e.message}}
async function loadSites(){const tenant=$('tenant').value.trim();if(!tenant)return;try{const d=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/sites');$('site').innerHTML='<option value="">Select a shop</option>'+d.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+' ('+esc(x.id)+')</option>').join('');await loadWorkers()}catch(e){$('workers').textContent=e.message}}
async function loadWorkers(){const tenant=$('tenant').value.trim(),site=$('site').value;if(!tenant||!site){$('workers').textContent='Select a shop to view its workers.';return}try{const d=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/workers?site_id='+encodeURIComponent(site));$('workers').innerHTML=d.items.length?'<table><tr><th>Employee code</th><th>Name</th><th>Role</th><th>Status</th><th>Action</th></tr>'+d.items.map(w=>'<tr><td>'+esc(w.employee_code)+'</td><td>'+esc(w.full_name)+'</td><td>'+esc(w.role)+'</td><td>'+(w.active?'Active':'Inactive')+'</td><td><button class="secondary" onclick="toggleWorker(&quot;'+esc(w.id)+'&quot;,'+(w.active?'false':'true')+')">'+(w.active?'Deactivate':'Reactivate')+'</button></td></tr>').join('')+'</table>':'No workers added to this shop yet.'}catch(e){$('workers').textContent=e.message}}
async function addWorker(){try{const tenant=$('tenant').value.trim(),site=$('site').value;if(!tenant||!site)throw Error('Select a tenant and shop first.');await api('/admin/tenants/'+encodeURIComponent(tenant)+'/workers?site_id='+encodeURIComponent(site),{method:'POST',body:JSON.stringify({employee_code:$('code').value.trim(),full_name:$('name').value.trim(),role:$('role').value})});$('code').value='';$('name').value='';$('notice').textContent='Worker added successfully.';$('notice').classList.remove('hidden');await loadWorkers()}catch(e){$('worker-error').textContent=e.message}}
async function toggleWorker(id,active){try{await api('/admin/workers/'+encodeURIComponent(id),{method:'PATCH',body:JSON.stringify({active})});await loadWorkers()}catch(e){$('worker-error').textContent=e.message}}
load();
</script></body></html>"""


@router.get("/edge/v1/workers")
def edge_workers(authorization: str | None = Header(default=None)):
    scope = authenticate_edge(authorization)
    with _db() as conn:
        rows = conn.execute(
            "SELECT id,employee_code,full_name,role,active,updated_at FROM portal_workers WHERE tenant_id=? AND site_id=? ORDER BY full_name",
            (scope["tenant_id"], scope["site_id"])
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/portal/settings", response_class=HTMLResponse)
def settings_page():
    return HTMLResponse(SETTINGS_HTML)


SETTINGS_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnapKey | Settings</title>
<style>
:root{font-family:Inter,Segoe UI,Arial,sans-serif;color:#17243a;background:#f4f7fb;--line:#e4eaf2;--muted:#718096;--blue:#2563eb}
*{box-sizing:border-box}body{margin:0}.shell{max-width:1120px;margin:auto;padding:28px 20px}
header{background:#fff;border-bottom:1px solid var(--line)}.top{display:flex;align-items:center;justify-content:space-between;gap:16px}
.brand{font-size:20px;font-weight:800}.brand span{color:var(--blue)}.muted{color:var(--muted);font-size:13px}
main{padding-top:28px}.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:22px;margin:16px 0;box-shadow:0 8px 28px #18345b0a}
h1{font-size:26px;margin:0 0 6px}h2{font-size:17px;margin:0 0 16px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
label{display:block;font-size:12px;font-weight:700;margin:0 0 6px;color:#526176}
input{width:100%;height:42px;border:1px solid #cbd5e1;border-radius:8px;padding:0 11px;font:inherit}
button{border:0;border-radius:8px;padding:11px 16px;background:var(--blue);color:white;font-weight:700;cursor:pointer}
button.secondary{background:#edf2f8;color:#24344d}.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.status{display:inline-block;border-radius:30px;padding:6px 10px;background:#fff7e6;color:#9a6700;font-size:12px;font-weight:700}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:12px;border-bottom:1px solid var(--line);font-size:13px}th{color:var(--muted);font-size:11px;text-transform:uppercase}
.notice{padding:12px;border-radius:9px;background:#eff6ff;color:#1e40af;font-size:13px}.hidden{display:none}
@media(max-width:680px){.grid{grid-template-columns:1fr}.shell{padding:18px 14px}}
</style></head><body>
<header><div class="shell top"><div><div class="brand">SNAPKEY <span>VISION AI</span></div><div class="muted">Multi-shop control centre</div></div><div class="row"><a href="/portal/workers">Workers</a><a href="/portal/alerts">Alerts</a><a href="/portal/live">Live Feeds</a><a href="/portal/dashboard">Activity dashboard</a><button id="logout" class="secondary hidden" onclick="logout()">Sign out</button></div></div></header>
<main class="shell">
<section id="login" class="card"><h1>Sign in</h1><p class="muted">Use your platform or shop administrator account.</p><div class="grid" style="margin:18px 0">
<div><label>Email</label><input id="email" type="email" autocomplete="username"></div><div><label>Password</label><input id="password" type="password" autocomplete="current-password"></div></div><button onclick="login()">Sign in</button><p id="login-error" class="muted"></p></section>
<section id="app" class="hidden"><h1>Settings & device connections</h1><p class="muted">Manage shop identity and securely connect the existing Windows edge application.</p>
<div class="card"><div class="row"><div><h2>Account</h2><p id="account" class="muted"></p></div><span id="role" class="status"></span></div></div>
<div id="create-shop" class="card hidden"><h2>Create a shop and its administrator</h2><div class="grid">
<div><label>Business / tenant name</label><input id="tenant-name" placeholder="Example Retail Group"></div><div><label>Tenant ID</label><input id="tenant-id" placeholder="tenant_001"></div>
<div><label>Shop name</label><input id="shop-name" placeholder="Main Street Shop"></div><div><label>Shop ID</label><input id="site-id" placeholder="shop_001"></div>
<div><label>Shop admin email</label><input id="admin-email" type="email"></div><div><label>Temporary password (12+ characters)</label><input id="admin-password" type="password"></div>
</div><p style="margin:14px 0"><button onclick="createShop()">Create shop</button></p></div>
<div id="add-site-card" class="card hidden"><h2>Add another shop to an existing tenant</h2><div class="grid"><div><label>Tenant ID</label><input id="new-site-tenant" placeholder="tenant_001"></div><div><label>New shop ID</label><input id="new-site-id" placeholder="shop_002"></div><div><label>Shop name</label><input id="new-site-name" placeholder="Second branch"></div></div><p style="margin:14px 0"><button onclick="addSite()">Add shop</button></p></div>
<div class="card"><div class="row"><h2>Shops & device status</h2><button class="secondary" onclick="load()">Refresh</button></div><div id="shops" class="muted">Loading…</div><div id="devices" style="margin-top:18px" class="muted">No device records yet.</div></div>
<div id="device-card" class="card"><h2>Connect a Windows EXE</h2><p class="muted">Create a unique credential for one shop device. The token is shown once; paste it into that shop's local EXE cloud-sync configuration.</p>
<div class="grid"><div><label>Tenant ID</label><input id="device-tenant" placeholder="tenant_001" onchange="loadSites()"></div><div><label>Shop</label><select id="device-site"><option value="">Select a shop</option></select></div><div><label>Device ID</label><input id="device-edge" placeholder="edge_shop_001"></div></div>
<p style="margin:14px 0"><button onclick="provision()">Generate device credential</button></p><div id="credential" class="notice hidden"></div></div>
</section></main>
<script>
const $=id=>document.getElementById(id);
async function api(url,opts={}){const r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Request failed');return d}
async function login(){try{await api('/auth/login',{method:'POST',body:JSON.stringify({email:$('email').value,password:$('password').value})});await load()}catch(e){$('login-error').textContent=e.message}}
async function logout(){await api('/auth/logout',{method:'POST'});location.reload()}
async function load(){try{const me=await api('/auth/me');$('login').classList.add('hidden');$('app').classList.remove('hidden');$('logout').classList.remove('hidden');$('account').textContent=me.email;$('role').textContent=me.role==='super_admin'?'SUPER ADMIN':'SHOP ADMIN';let tenantIds=[];if(me.role==='super_admin'){$('create-shop').classList.remove('hidden');$('add-site-card').classList.remove('hidden');const t=await api('/admin/tenants');$('shops').innerHTML='<table><tr><th>Tenant</th><th>Name</th><th>Shops</th></tr>'+t.items.map(x=>'<tr><td>'+esc(x.id)+'</td><td>'+esc(x.name)+'</td><td>'+x.site_count+'</td></tr>').join('')+'</table>';tenantIds=t.items.map(x=>x.id)}else{$('shops').textContent='Your account is restricted to tenant '+me.tenant_id+'.';$('create-shop').classList.add('hidden');$('device-tenant').value=me.tenant_id;$('device-tenant').readOnly=true;tenantIds=[me.tenant_id]}if(me.role==='super_admin')$('device-tenant').readOnly=false;await loadSites();const lists=await Promise.all(tenantIds.map(id=>api('/admin/tenants/'+encodeURIComponent(id)+'/devices')));const rows=lists.flatMap(x=>x.items);$('devices').innerHTML=rows.length?'<table><tr><th>Device</th><th>Shop</th><th>Last heartbeat</th><th>Status</th><th>Action</th></tr>'+rows.map(x=>{const age=x.last_seen_at?Date.now()-Date.parse(x.last_seen_at):Infinity;const state=x.revoked?'Revoked':age<90000?'Online':x.last_seen_at?'Offline':'Waiting';return '<tr><td>'+esc(x.edge_id)+'</td><td>'+esc(x.site_id)+'</td><td>'+esc(x.last_seen_at||'Never received')+'</td><td>'+state+'</td><td>'+(!x.revoked?'<button class="secondary" onclick="revokeDevice(&quot;'+esc(x.id)+'&quot;)">Revoke</button>':'')+'</td></tr>'}).join('')+'</table>':'No devices provisioned yet.'}catch(e){$('login').classList.remove('hidden');$('login-error').textContent=e.message}}
async function loadSites(){const tenant=$('device-tenant').value.trim();if(!tenant)return;$('device-site').innerHTML='<option value="">Loading shops…</option>';try{const data=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/sites');$('device-site').innerHTML='<option value="">Select a shop</option>'+data.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+' ('+esc(x.id)+')</option>').join('')}catch(e){$('device-site').innerHTML='<option value="">Unable to load shops</option>'}}
async function revokeDevice(id){if(!confirm('Revoke this device credential? The EXE will no longer be able to sync.'))return;try{await api('/admin/devices/'+encodeURIComponent(id)+'/revoke',{method:'POST'});await load()}catch(e){alert(e.message)}}
async function addSite(){try{await api('/admin/tenants/'+encodeURIComponent($('new-site-tenant').value)+'/sites',{method:'POST',body:JSON.stringify({site_id:$('new-site-id').value,name:$('new-site-name').value})});alert('Shop added.');await load()}catch(e){alert(e.message)}}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function createShop(){try{await api('/admin/tenants',{method:'POST',body:JSON.stringify({name:$('tenant-name').value,tenant_id:$('tenant-id').value,shop_name:$('shop-name').value,site_id:$('site-id').value,admin_email:$('admin-email').value,temporary_password:$('admin-password').value})});alert('Shop and administrator created.');await load()}catch(e){alert(e.message)}}
async function provision(){try{const d=await api('/admin/tenants/'+encodeURIComponent($('device-tenant').value)+'/sites/'+encodeURIComponent($('device-site').value)+'/devices',{method:'POST',body:JSON.stringify({edge_id:$('device-edge').value})});$('credential').classList.remove('hidden');$('credential').textContent='Copy this one-time credential now. Add these values to the EXE config.yaml:\nedge:\n  edge_id: '+d.edge_id+'\n  tenant_id: '+d.tenant_id+'\n  site_id: '+d.site_id+'\ncloud_sync:\n  enabled: true\n  base_url: '+location.origin+'\n  api_token: '+d.api_token}catch(e){alert(e.message)}}
load();
</script></body></html>"""

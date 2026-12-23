from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from camera_service.licensing import sign_license_payload
from cloud_portal.storage import PortalStore
from cloud_portal.feed_store import LatestFeedCache
from cloud_portal.admin import router as admin_router, current_user, authenticate_edge

store = PortalStore(os.getenv("SNAPKEY_PORTAL_DB", "data/cloud_portal.db"))
feed_cache = LatestFeedCache(stale_after_seconds=12.0)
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


@app.get("/portal/dashboard", response_class=HTMLResponse)
def portal_dashboard(user=Depends(current_user)):
    return HTMLResponse("""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SnapKey Dashboard</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#17243a;font:15px Inter,Segoe UI,Arial,sans-serif}
header{background:#fff;border-bottom:1px solid #e2e8f0;padding:18px 24px;display:flex;justify-content:space-between;align-items:center}
main{max-width:1180px;margin:28px auto;padding:0 18px}.muted{color:#718096;font-size:13px}
.controls,.metrics,.content{display:grid;gap:14px}.controls{grid-template-columns:1fr 1fr auto;background:white;padding:18px;border:1px solid #e2e8f0;border-radius:12px}
input,button{height:40px;border:1px solid #cbd5e1;border-radius:8px;padding:0 12px;font:inherit}button{background:#2563eb;color:white;border:0;font-weight:700;cursor:pointer}
.metrics{grid-template-columns:repeat(4,1fr);margin:18px 0}.metric,.panel{background:white;border:1px solid #e2e8f0;border-radius:12px;padding:18px}
.metric span{font-size:12px;color:#718096}.metric strong{display:block;font-size:26px;margin-top:8px}
.content{grid-template-columns:1.4fr .6fr}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:620px}th,td{text-align:left;padding:11px;border-bottom:1px solid #edf2f7;font-size:13px}th{font-size:11px;color:#718096}
@media(max-width:760px){.controls,.metrics,.content{grid-template-columns:1fr}}
</style></head><body>
<header><div><b>SNAPKEY VISION AI</b><div class="muted">Cloud activity dashboard</div></div><a href="/portal/settings">Settings</a></header>
<main><h1>Shop activity</h1><p class="muted">Camera analysis remains on the Windows device; this page shows events synced to the cloud.</p>
<section class="controls"><input id="tenant" placeholder="Tenant ID"><input id="site" placeholder="Optional shop ID"><button onclick="loadData()">Refresh</button></section>
<section class="metrics"><div class="metric"><span>Shops</span><strong id="sites">0</strong></div><div class="metric"><span>Connected devices</span><strong id="edges">0</strong></div><div class="metric"><span>Alerts / incidents</span><strong id="alerts">0</strong></div><div class="metric"><span>Attendance events</span><strong id="attendance">0</strong></div></section>
<section class="content"><div class="panel"><h2>Latest events</h2><div class="tablewrap"><table><thead><tr><th>Time</th><th>Type</th><th>Shop</th><th>Camera</th></tr></thead><tbody id="events"><tr><td colspan="4">Loading…</td></tr></tbody></table></div></div><div class="panel"><h2>Event breakdown</h2><div id="mix" class="muted">Loading…</div></div></section><p id="error" class="muted"></p></main>
<script>
const $=id=>document.getElementById(id);
async function api(url){const r=await fetch(url);const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Unable to load data');return d}
function esc(s){return String(s??'-').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function loadData(){try{$('error').textContent='';const me=await api('/auth/me');if(me.role!=='super_admin')$('tenant').value=me.tenant_id;const tenant=$('tenant').value.trim()||me.tenant_id;const site=$('site').value.trim();const summary=await api('/portal/v1/tenants/'+encodeURIComponent(tenant)+'/summary');const params=new URLSearchParams({limit:'50'});if(site)params.set('site_id',site);const events=await api('/portal/v1/tenants/'+encodeURIComponent(tenant)+'/events?'+params);const counts=summary.events||{};$('sites').textContent=summary.sites||0;$('edges').textContent=summary.edges||0;$('alerts').textContent=Object.entries(counts).filter(([k])=>k.includes('ALERT')||k.includes('INCIDENT')).reduce((n,[,v])=>n+v,0);$('attendance').textContent=(counts.ATTENDANCE_ENTRY||0)+(counts.ATTENDANCE_EXIT||0);$('mix').innerHTML=Object.keys(counts).length?Object.entries(counts).map(([k,v])=>'<p>'+esc(k)+': <b>'+v+'</b></p>').join(''):'No events yet';$('events').innerHTML=(events.items||[]).length?events.items.map(x=>'<tr><td>'+esc(x.event_time)+'</td><td>'+esc(x.event_type)+'</td><td>'+esc(x.site_id)+'</td><td>'+esc(x.camera_id)+'</td></tr>').join(''):'<tr><td colspan="4">No events found.</td></tr>'}catch(e){$('error').textContent=e.message}}
loadData();
</script></body></html>""")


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


@app.post("/edge/v1/feeds/{camera_id}/frame")
async def upload_live_frame(camera_id: str, request: Request, authorization: str | None = Header(default=None)):
    scope = authenticate_edge(authorization)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "image/jpeg":
        raise HTTPException(415, "Only JPEG frames are accepted.")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > 1_500_000:
                raise HTTPException(413, "Frame exceeds the 1.5 MB limit.")
        except ValueError:
            raise HTTPException(400, "Invalid content length.")
    frame = await request.body()
    if not frame or len(frame) > 1_500_000 or not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
        raise HTTPException(400, "Invalid or oversized JPEG frame.")
    try:
        received_at = feed_cache.put(scope["tenant_id"], scope["site_id"], scope["edge_id"], camera_id, frame)
    except ValueError as exc:
        raise HTTPException(429, str(exc))
    return {"ok": True, "camera_id": camera_id, "received_at": received_at}


@app.get("/portal/v1/tenants/{tenant_id}/cameras")
def tenant_cameras(tenant_id: str, site_id: str | None = None, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    return {"items": store.list_cameras(tenant_id, site_id=site_id)}


@app.get("/portal/cameras", response_class=HTMLResponse)
def portal_cameras_page(user=Depends(current_user)):
    return HTMLResponse("""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SnapKey | Cameras</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#17243a;font:15px Inter,Segoe UI,Arial,sans-serif}
header{background:#fff;border-bottom:1px solid #e2e8f0;padding:18px 24px;display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
nav{display:flex;gap:14px;flex-wrap:wrap}a{color:#2563eb;text-decoration:none}main{max-width:1180px;margin:28px auto;padding:0 18px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:18px;margin:14px 0}
.controls{display:flex;gap:12px;flex-wrap:wrap}input,select,button{height:40px;border:1px solid #cbd5e1;border-radius:8px;padding:0 12px;font:inherit}button{background:#2563eb;color:white;border:0;font-weight:700;cursor:pointer}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:11px;border-bottom:1px solid #edf2f7;font-size:13px}th{font-size:11px;color:#718096}.muted{color:#718096;font-size:13px}.ok{color:#087443}.warn{color:#9a6700}.offline{color:#b42318}
</style></head><body>
<header><div><b>SNAPKEY VISION AI</b><div class="muted">Central camera inventory · grouped by shop and PC</div></div>
<nav><a href="/portal/settings">Settings</a><a href="/portal/dashboard">Activity</a><a href="/portal/workers">Workers</a><a href="/portal/alerts">Alerts</a><a href="/portal/live">Live feeds</a></nav></header>
<main><h1>All shop cameras</h1><p class="muted">Camera inventory is reported by each registered Windows PC. Stream URLs and camera passwords are never sent to this page.</p>
<section class="card"><div class="controls"><input id="tenant" placeholder="Tenant ID"><select id="site"><option value="">All shops</option></select><button onclick="loadCameras()">Refresh</button></div><p id="status" class="muted"></p></section>
<section class="card"><div id="cameras" class="muted">Loading cameras…</div></section></main>
<script>
const $=id=>document.getElementById(id);
async function api(url){const r=await fetch(url);const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Unable to load cameras');return d}
function esc(v){return String(v??'-').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function init(){try{const me=await api('/auth/me');let tenants=[];if(me.role==='super_admin'){tenants=(await api('/admin/tenants')).items;$('tenant').value=tenants[0]?.id||'';$('tenant').addEventListener('change',loadSites)}else{$('tenant').value=me.tenant_id;$('tenant').disabled=true}await loadSites();await loadCameras()}catch(e){$('status').textContent=e.message}}
async function loadSites(){const tenant=$('tenant').value.trim();if(!tenant)return;const d=await api('/admin/tenants/'+encodeURIComponent(tenant)+'/sites');$('site').innerHTML='<option value="">All shops</option>'+d.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+' ('+esc(x.id)+')</option>').join('')}
async function loadCameras(){try{const tenant=$('tenant').value.trim();if(!tenant){$('status').textContent='No tenant selected.';return}const params=new URLSearchParams();if($('site').value)params.set('site_id',$('site').value);const d=await api('/portal/v1/tenants/'+encodeURIComponent(tenant)+'/cameras?'+params);const rows=d.items||[];$('status').textContent=rows.length+' camera(s) reported by connected PCs.';if(!rows.length){$('cameras').textContent='No camera inventory received yet. Open Cloud Connection on each PC and wait for its next heartbeat.';return}const groups={};for(const x of rows){const k=x.site_id+' / '+x.edge_id;(groups[k]??=[]).push(x)}$('cameras').innerHTML=Object.entries(groups).map(([k,items])=>'<h2>'+esc(k)+'</h2><div style="overflow:auto"><table><tr><th>Camera</th><th>Type</th><th>Role</th><th>Enabled</th><th>Camera status</th><th>PC last seen</th></tr>'+items.map(x=>{const age=x.edge_last_seen_at?Date.now()-Date.parse(x.edge_last_seen_at):Infinity;const pcOnline=age<90000;return '<tr><td>'+esc(x.name)+'<div class="muted">'+esc(x.camera_id)+'</div></td><td>'+esc(x.source_type)+'</td><td>'+esc(x.camera_role)+'</td><td>'+ (x.enabled?'Yes':'No')+'</td><td class="'+(x.online&&pcOnline?'ok':'warn')+'">'+(pcOnline?(x.online?'Online':'Offline'):'PC offline')+'</td><td>'+esc(x.edge_last_seen_at||'Never')+'</td></tr>'}).join('')+'</table></div>').join('')}catch(e){$('status').textContent=e.message}}
init();
</script></body></html>""")


@app.get("/portal/v1/tenants/{tenant_id}/feeds")
def tenant_live_feeds(tenant_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    return {"items": feed_cache.list_feeds(tenant_id)}


@app.get("/portal/v1/tenants/{tenant_id}/feeds/{site_id}/{camera_id}/snapshot")
def live_feed_snapshot(tenant_id: str, site_id: str, camera_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    frame = feed_cache.get(tenant_id, site_id, camera_id)
    if not frame:
        raise HTTPException(404, "No recent live frame is available.")
    return Response(content=frame["frame"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/portal/v1/tenants/{tenant_id}/alerts")
def tenant_alerts(tenant_id: str, site_id: str | None = None, status: str | None = None, limit: int = 100, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    if status and status.upper() not in {"OPEN", "ACKNOWLEDGED"}:
        raise HTTPException(400, "Status must be OPEN or ACKNOWLEDGED.")
    return {"items": store.list_alerts(tenant_id, site_id=site_id, status=status, limit=limit)}


@app.post("/portal/v1/tenants/{tenant_id}/alerts/{alert_id}/acknowledge")
def acknowledge_tenant_alert(tenant_id: str, alert_id: str, user=Depends(current_user)):
    if user["role"] != "super_admin" and user["tenant_id"] != tenant_id:
        raise HTTPException(403, "Tenant access denied.")
    alert = store.acknowledge_alert(tenant_id, alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found.")
    return alert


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

# SnapKey Vision AI

Professional edge AI system for camera setup, live preview, YOLO object tracking, jewellery security alerts, face enrollment, known-person recognition, attendance presence, break events, and unknown-person alerts.

## Quick Start

```powershell
cd "C:\path\to\camera-automation"
python -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install --upgrade pip
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
$env:PORT="8091"
.\.venv311\Scripts\python.exe -m camera_service.launcher
```

Open:

```text
http://127.0.0.1:8091/setup
```

If the browser shows an old screen, press `Ctrl + F5`.

## Camera Sources

Use one of these in **Camera Source**:

```text
rtsp://USER:PASS@CAMERA_IP:554/Streaming/Channels/102
1
dshow:USB Camera
```

For Hikvision cameras, prefer the substream `/Streaming/Channels/102` for smoother AI processing.

For Windows USB camera testing, use:

```text
dshow:USB Camera
```

## Demo Flow

1. Go to **Cameras**.
2. Add camera and click **TEST CONNECTION**.
3. Save camera.
4. Use **LIVE** for smooth raw stream.
5. Use **TRACKING** for YOLO boxes, track IDs, and known-face labels.
6. Go to **Personnel**.
7. Add person with name, employee code, role, and a clear face image.
8. Open **TRACKING** and stand close enough for the face to be visible.
9. Go to **Attendance** to see presence and break/person events.
10. Go to **Unknown Persons** or watch the top alert banner for unidentified-person incidents.

## Personnel And Face Enrollment

Use a clear front-facing image with exactly one usable face.

Good enrollment image:

```text
Bright lighting
Face looking at camera
Face is not tiny
No blur
Only one person in the image
```

If enrollment fails, capture a closer face image and upload again.

## Attendance Behavior

The system has two separate concepts:

```text
Attendance entry/exit: requires line-crossing camera configuration.
Break / removed from view: starts when a recognized person disappears from camera view.
```

When a recognized worker leaves the camera view:

```text
BREAK_START is stored with name, time, and camera.
```

When the worker returns and is recognized again:

```text
BREAK_END is stored with name, time, and camera.
```

These records are visible in **Attendance -> Break / Person Events**.

## Unknown Alerts

If unknown detection is enabled and an unrecognized person is confirmed, the UI shows a red alert banner and lists incidents in **Unknown Persons**.

Open incidents can be acknowledged from the UI.

## Edge And Cloud Sync

The product is designed as a local edge agent plus cloud platform.

```text
Local PC: cameras, models, tracking, recognition, evidence, offline queue
Cloud: login UI, reports, WhatsApp alerts, central database, snapshots/clips
```

The local agent queues events in SQLite. Configure `cloud_sync` in `config.yaml` when the platform API is ready.

Live camera/tracking should stay local for scale and speed. The cloud should receive only business events and evidence:

```text
Attendance: name, ID, event time, camera, snapshot
Alerts: unknown inside, crowd/queue, short evidence window
Evidence target: previous 30 seconds + next 30 seconds when clip capture is enabled
```

For paid deployments, set `edge.activation_required: true` and activate the edge from the cloud portal. Without activation, local setup/demo can still run, but cloud sync and paid alert delivery remain blocked.

Useful endpoints:

```text
GET  /api/v1/edge/status
POST /api/v1/edge/sync
GET  /api/v1/alerts/preview
GET  /api/v1/license/status
GET  /api/v1/license/machine-code
POST /api/v1/license/install
```

Cloud sync is disabled by default so client demos keep working offline.

Local portal MVP for development:

```powershell
.\.venv311\Scripts\uvicorn.exe cloud_portal.api:app --host 0.0.0.0 --port 9000
```

Then configure the edge:

```yaml
cloud_sync:
  enabled: true
  base_url: http://127.0.0.1:9000
  api_token: CHANGE_ME
```

Set `SNAPKEY_EDGE_API_TOKEN` on the portal when you want the receiver to require the same bearer token.

Development license issuing:

```powershell
.\.venv311\Scripts\python.exe tools\generate_license_keys.py
$env:SNAPKEY_LICENSE_PRIVATE_KEY="PRIVATE_KEY_FROM_GENERATOR"
.\.venv311\Scripts\uvicorn.exe cloud_portal.api:app --host 0.0.0.0 --port 9000
```

Production rule: keep the private key only on your server. Client machines should receive only the public key and the signed license document.

## Common Fixes

Port already busy:

```powershell
$env:PORT="8092"
.\.venv311\Scripts\python.exe -m camera_service.launcher
```

USB camera locked by another app:

```powershell
ffmpeg -hide_banner -y -f dshow -i video="USB Camera" -frames:v 1 -update 1 camera_test_frame.jpg
```

If FFmpeg says the device is already in use, close browser camera tabs, Teams/Zoom/OBS/Camera app, unplug/replug the USB camera, or restart Windows.

Push latest code:

```powershell
git push origin main
```


## Multi-shop cloud settings (development)

The cloud portal now provides a first-stage Settings page at `/portal/settings` with two roles:

- **Super Admin**: creates tenant/shop records, creates each shop administrator, provisions edge-device credentials, and views device heartbeat status across shops.
- **Shop Admin**: signs in to a tenant-scoped account, selects one of that tenant's registered shops, and provisions/revokes devices only within that tenant. Tenant event and device queries are restricted to that tenant.

Configure these server environment variables before starting the portal:

```powershell
$env:SNAPKEY_PORTAL_SESSION_SECRET = "GENERATE_A_LONG_RANDOM_SECRET"
$env:SNAPKEY_SUPERADMIN_EMAIL = "admin@example.com"
$env:SNAPKEY_SUPERADMIN_PASSWORD = "USE_A_UNIQUE_LONG_PASSWORD"
$env:SNAPKEY_COOKIE_SECURE = "1"
```

Use `SNAPKEY_COOKIE_SECURE=1` behind HTTPS. For isolated local HTTP development only, set it to `0`. Do not commit production secrets to Git or put the portal session secret on a shop PC.

Start the portal using the existing command, then open:

```text
https://YOUR-PORTAL-HOST/portal/settings
```

Create a tenant/shop and its administrator. Then provision a unique edge device credential for that shop. The raw device token is displayed once; copy it directly into that shop's EXE configuration. The Settings page provides the matching `edge.edge_id`, `edge.tenant_id`, `edge.site_id`, `cloud_sync.base_url`, and `cloud_sync.api_token` values.

The Windows EXE continues to process cameras locally and retains its existing SQLite event queue. The existing background sync worker now also sends a heartbeat at the configured sync interval. The Settings page marks a device online when its last heartbeat is within 90 seconds; otherwise it displays offline or waiting. The authenticated activity dashboard remains available at `/portal/dashboard`, with tenant-scoped event summaries and recent events. The Live Feeds page is available at `/portal/live`. Live preview is explicitly opt-in on each edge PC using `live_feed.enabled: true`; enabling event cloud sync alone does not transmit video. The edge relays one resized JPEG preview per second over HTTPS, and the cloud keeps only the latest frame in process memory (no cloud video recording or disk persistence). Stale frames are hidden after 12 seconds and uploads are rate-limited. This first relay is designed for a single cloud portal process; a multi-instance deployment needs a shared ephemeral frame cache before scaling out. The alert centre is available at `/portal/alerts`; it lists synced alert/incident event types, filters by shop and status, and supports acknowledgement without deleting the original event. Alert records are tenant-scoped, and duplicate event retries do not reset an acknowledged status. The worker directory is available at `/portal/workers`; it stores basic employee roster details (employee code, name, role, shop and active status), not biometric templates. The existing EXE sync worker downloads the assigned shop's roster and updates its local personnel records while preserving any locally enrolled face profiles.

**Important deployment notes:** use HTTPS, a unique high-entropy session secret, a unique password for the Super Admin, and a protected server database. Device credentials are stored as SHA-256 hashes and can be revoked. Tenant summary/event APIs require a signed-in account and enforce tenant scope. This is the first implementation stage; complete automated test execution and production security review before deploying it to shops.

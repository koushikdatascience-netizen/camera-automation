# Evergreen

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

## Windows manager review

Build a single-file Windows executable with:

```powershell
.\packaging\windows\build_windows.ps1
```

The review artifact is `dist\Evergreen.exe`. Use this local build for manager review before starting cloud deployment work. It runs in local demo mode without a license, and cloud sync is disabled by default. Camera video and inference stay on the PC. The two safety detectors run locally; see [model attributions and limits](models/ATTRIBUTION.md). Model weights are excluded from Git, so keep their files in `models\` before building.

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

## Safety detection tuning

Safety detection uses dedicated local weights configured under `safety_detection`
in `config.yaml`. Defaults are fire/smoke YOLO26s, cigarette YOLO11m, and an
Indian rupee note detector. Set `EVERGREEN_FIRE_MODEL`, `EVERGREEN_SMOKING_MODEL`,
or `EVERGREEN_MONEY_MODEL` to override a checkpoint path without changing the
config. Inference uses 960px on CPU and 1280px with FP16 when CUDA is available.
The per-class confidence, N-of-M persistence, and cooldown defaults are shown in
`config.example.yaml`.

Money detection is scoped to a normalized rectangle saved on each camera. Mark
the drawer rectangle in Camera Setup after testing the camera preview; notes
outside that crop are never sent to the money model. Fire, smoke, and
cigarette/bidi-like detection continue across the full frame.

For site-specific hard-negative fine-tuning, prepare an Ultralytics dataset YAML
and run:

```powershell
python tools\train_custom.py --data path\to\dataset.yaml
```

Add empty matching label files for negative frames such as empty counters,
receipts, orange clothing, steam, and light glare. Validate the resulting weights
on representative site footage before deploying them.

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

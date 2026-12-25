# Evergreen single EXE review build

The first delivery is one Windows executable for manager review and local testing. Cloud deployment stays out of this review step.

## Build machine

Use a Windows x64 build machine with Python 3.11 and the app dependencies installed. PyInstaller is listed in `requirements.txt`.

```powershell
cd "C:\path\to\camera-automation"
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install --upgrade pip
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
.\packaging\windows\build_windows.ps1
```

The build output is:

```text
dist\Evergreen.exe
```

Send this file to the manager for the first review. The EXE includes the Python runtime and installed application dependencies. It stores writable settings and local records under `C:\ProgramData\Evergreen` when run as a packaged app.

## Manager test flow

1. Copy `Evergreen.exe` to a Windows x64 machine.
2. Run it and allow the local app to start.
3. Open `http://127.0.0.1:8091/setup` if the browser does not open automatically.
4. Check the evergreen sidebar, add/save a camera, and test local preview.
5. Confirm local-only status before cloud work starts.

The app does not upload camera video by default. Cloud sync remains disabled unless explicitly configured and licensed.

This manager-review build runs in local demo mode and does not require a license. It ignores an activation-required setting from an older saved config so that license expiry cannot block camera setup during review. Keep this review hook out of any production EXE; production builds should use the normal signed-license flow.

## Model files

The build script includes `models\fire_smoke_yolo26s.pt`, `models\cigarette_yolo11m.pt`, and `models\inr_currency_yolov8n.pt` when present. Those local models power fire, smoke, cigarette/bidi-like item, and visible Indian rupee note detection with tracked boxes, audible alerts, alert records, and 10-second clips. Detections need repeated evidence across recent frames before alerting. The weights are excluded from Git; see [model attributions and limits](../../models/ATTRIBUTION.md) for their sources and limitations. If weights are missing, the EXE still builds but the corresponding features will not run. The legacy general detector and scissors weights remain optional.

## Optional installer

If an installer is needed after the single EXE has passed review, install Inno Setup 6 and run:

```powershell
.\packaging\windows\build_installer.ps1
```

The installer wraps the same `dist\Evergreen.exe` for easier installation. It is not needed for the manager's first test.

## Automatic updates

Production installers include the signed-manifest updater. It checks the stable
channel at startup and every six hours, verifies the Ed25519 signature, downloads
the versioned installer, verifies its SHA-256, then asks Windows for elevation.
The Inno Setup installer closes and restarts Evergreen after replacing the app.
Manager-review EXEs deliberately have updates disabled and do not use the
production signing key.

The first production release is `1.0.1`. Machines running earlier portable EXEs
must run the `EvergreenSetup-1.0.1-<commit>.exe` installer once. Future releases
can then be installed from the Evergreen update banner. Use the same AppId so an
existing installer installation updates in place and keeps its ProgramData data.

The signed update registry is served by `cloud_portal.api`. Deploy it with
`cloud-deploy.yml` before publishing a Windows release. Configure
`CAMERA_UPDATE_PUBLISH_KEY` in the portal host environment and as a GitHub
production environment secret. The release workflow also needs
`CAMERA_UPDATE_SIGNING_PRIVATE_KEY`; keep that private key out of Git and out of
the portal host. The matching public key is embedded in the client updater.
Generate a replacement pair with `python tools\generate_update_signing_key.py`
only when rotating keys, then update the embedded public key and GitHub secret
together.

Keep `./data` on persistent storage on the cloud host. Its HTTPS reverse proxy
must allow request bodies up to 1 GB and long uploads for the installer.

Production release workflow: run **Camera Eye Windows Release** with `publish`
enabled. It downloads model assets at pinned SHA-256 values, builds without the
review license bypass, versions the installer, signs a manifest, and publishes
the installer plus manifest. Increase `APP_VERSION` in
`camera_service/version.py` for each new release. The auto-update service uses
HTTPS and verifies both the signed manifest and installer checksum. Installer
elevation may show a Windows UAC prompt.

PyInstaller packages the app but is not strong source-code protection. Code signing, model delivery, and production license/cloud configuration can be handled after the local review is accepted.

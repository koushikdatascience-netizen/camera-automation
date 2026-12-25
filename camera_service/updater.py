from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from camera_service.version import APP_VERSION


UPDATE_PUBLIC_KEY_B64 = "pLxBXZaof2aNU/xjOefNWLqm7/4DvEY6l6mUnCnd7aw="
UPDATE_MANIFEST_URL = "https://camera.snapkey.ai/v1/edge-updates/latest?channel=stable&platform=windows-x64"
UPDATE_HOST = "camera.snapkey.ai"
UPDATE_CHECK_INTERVAL_SECONDS = 6 * 60 * 60
MAX_INSTALLER_BYTES = 1024 * 1024 * 1024


def _canonical_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _version_tuple(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+(?:\.\d+){1,3}", value or ""):
        raise ValueError("Invalid release version")
    return tuple(int(part) for part in value.split("."))


class UpdateManager:
    def __init__(self, enabled: bool | None = None):
        if enabled is None:
            enabled = getattr(sys, "frozen", False) and os.environ.get("EVERGREEN_UPDATES_ENABLED", "1") != "0"
        self.enabled = bool(enabled)
        self.manifest_url = os.environ.get("EVERGREEN_UPDATE_MANIFEST_URL", UPDATE_MANIFEST_URL)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest_manifest: dict | None = None
        self._status: dict = {"enabled": self.enabled, "available": False, "current_version": APP_VERSION}

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name="EvergreenUpdateCheck", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as exc:
                with self._lock:
                    self._status = {"enabled": True, "available": False, "current_version": APP_VERSION, "error": str(exc)}
            self._stop.wait(UPDATE_CHECK_INTERVAL_SECONDS)

    def status(self) -> dict:
        with self._lock:
            return dict(self._status)

    def check(self) -> dict:
        if not self.enabled:
            return self.status()
        parsed = urlparse(self.manifest_url)
        if parsed.scheme != "https" or parsed.hostname != UPDATE_HOST:
            raise ValueError("Update manifest must use the configured Evergreen HTTPS host")
        request = urllib.request.Request(self.manifest_url, headers={"Accept": "application/json", "User-Agent": "EvergreenUpdater/1"})
        with urllib.request.urlopen(request, timeout=15) as response:
            document = json.loads(response.read(256 * 1024).decode("utf-8"))
        payload = document.get("manifest") or {}
        signature = document.get("signature") or ""
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(UPDATE_PUBLIC_KEY_B64))
        try:
            key.verify(base64.b64decode(signature), _canonical_json(payload))
        except (InvalidSignature, ValueError) as exc:
            raise ValueError("Update manifest signature is invalid") from exc
        if payload.get("channel") != "stable" or payload.get("platform") != "windows-x64":
            raise ValueError("Update manifest targets a different channel or platform")
        version = str(payload.get("version") or "")
        available = _version_tuple(version) > _version_tuple(APP_VERSION)
        download_url = str(payload.get("installer_url") or "")
        download_parsed = urlparse(download_url)
        if available and (download_parsed.scheme != "https" or download_parsed.hostname != UPDATE_HOST):
            raise ValueError("Update installer URL is not trusted")
        status = {"enabled": True, "available": available, "current_version": APP_VERSION}
        if available:
            status.update({"version": version, "release_notes": str(payload.get("release_notes") or ""), "build_id": payload.get("build_id")})
        with self._lock:
            self._status = status
            self._latest_manifest = payload
        return dict(status)

    def download_and_install(self) -> dict:
        if not self.enabled or not getattr(sys, "frozen", False):
            raise RuntimeError("Automatic installation is available in the installed Windows app only")
        current = self.check()
        if not current.get("available"):
            return {"started": False, "message": "Evergreen is already up to date."}
        with self._lock:
            payload = dict(self._latest_manifest or {})
        if not payload:
            raise RuntimeError("No verified update manifest is cached")
        installer_url = str(payload["installer_url"])
        expected_sha = str(payload.get("sha256", "")).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
            raise ValueError("Update manifest has an invalid installer checksum")
        root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Evergreen" / "updates"
        root.mkdir(parents=True, exist_ok=True)
        installer = root / f"EvergreenSetup-{current['version']}.exe"
        temporary = installer.with_suffix(".download")
        request = urllib.request.Request(installer_url, headers={"User-Agent": "EvergreenUpdater/1"})
        digest = hashlib.sha256()
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_INSTALLER_BYTES:
                        raise ValueError("Update installer exceeds the allowed size")
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != expected_sha:
                raise ValueError("Downloaded installer checksum does not match the signed manifest")
            temporary.replace(installer)
            import ctypes
            args = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /SP-"
            result = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(installer), args, str(root), 1)
            if result <= 32:
                raise RuntimeError(f"Windows could not start the Evergreen installer (ShellExecute {result})")
            return {"started": True, "version": current["version"], "message": "Windows will ask for permission, then install and restart Evergreen."}
        except Exception:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise

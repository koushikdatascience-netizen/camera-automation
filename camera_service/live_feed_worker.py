from __future__ import annotations

import threading
import time
from typing import Any

import cv2
import numpy as np


class LiveFeedWorker:
    """Uploads one low-resolution preview frame per second over the existing outbound edge connection."""

    def __init__(self, camera_manager, cloud_client, edge_config, config=None):
        self.camera_manager = camera_manager
        self.cloud_client = cloud_client
        self.edge_config = edge_config
        self.config = config
        fps = getattr(config, "fps", 1.0)
        self.enabled = bool(getattr(config, "enabled", False))
        self.interval = 1.0 / max(0.2, min(float(fps), 2.0))
        self._stop = threading.Event()
        self._monitor: threading.Thread | None = None
        self._camera_threads: dict[str, tuple[threading.Event, threading.Thread]] = {}
        self._lock = threading.RLock()
        self.last_errors: dict[str, str] = {}

    def start(self) -> None:
        if not self.enabled or not self.cloud_client.enabled() or (self._monitor and self._monitor.is_alive()):
            return
        self._stop.clear()
        self._monitor = threading.Thread(target=self._monitor_cameras, name="edge-live-feed-monitor", daemon=True)
        self._monitor.start()

    def shutdown(self) -> None:
        self._stop.set()
        with self._lock:
            entries = list(self._camera_threads.values())
            self._camera_threads.clear()
        for stop_event, _ in entries:
            stop_event.set()
        for _, thread in entries:
            if thread.is_alive():
                thread.join(timeout=2)
        if self._monitor and self._monitor.is_alive():
            self._monitor.join(timeout=2)

    def _monitor_cameras(self) -> None:
        while not self._stop.is_set():
            try:
                cameras = self.camera_manager.list_cameras()
            except Exception:
                cameras = []
            enabled = {camera.camera_id: camera for camera in cameras if getattr(camera, "enabled", False)}
            with self._lock:
                for camera_id in list(self._camera_threads):
                    stop_event, thread = self._camera_threads[camera_id]
                    if camera_id not in enabled or not thread.is_alive():
                        stop_event.set()
                        self._camera_threads.pop(camera_id, None)
                for camera_id, camera in enabled.items():
                    if camera_id in self._camera_threads:
                        continue
                    stop_event = threading.Event()
                    thread = threading.Thread(
                        target=self._stream_camera,
                        args=(camera, stop_event),
                        name=f"edge-live-feed-{camera_id}",
                        daemon=True,
                    )
                    self._camera_threads[camera_id] = (stop_event, thread)
                    thread.start()
            self._stop.wait(5)

    @staticmethod
    def _jpeg_from_mjpeg_chunk(chunk: bytes) -> bytes | None:
        marker = b"\r\n\r\n"
        if marker not in chunk:
            return None
        _, frame = chunk.split(marker, 1)
        frame = frame.rstrip(b"\r\n")
        return frame if frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9") else None

    @staticmethod
    def _preview_jpeg(frame: bytes) -> bytes | None:
        decoded = cv2.imdecode(np.frombuffer(frame, dtype=np.uint8), cv2.IMREAD_COLOR)
        if decoded is None:
            return None
        height, width = decoded.shape[:2]
        scale = min(1280 / max(1, width), 720 / max(1, height), 1.0)
        if scale < 1.0:
            decoded = cv2.resize(decoded, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", decoded, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        if not ok:
            return None
        data = encoded.tobytes()
        return data if len(data) <= 1_500_000 else None

    def _stream_camera(self, camera: Any, stop_event: threading.Event) -> None:
        while not self._stop.is_set() and not stop_event.is_set():
            last_sent = 0.0
            try:
                for chunk in self.camera_manager.iter_rtsp_mjpeg(camera.rtsp_url):
                    if self._stop.is_set() or stop_event.is_set():
                        break
                    now = time.monotonic()
                    if now - last_sent < self.interval:
                        continue
                    frame = self._jpeg_from_mjpeg_chunk(chunk)
                    if not frame:
                        continue
                    preview = self._preview_jpeg(frame)
                    if not preview:
                        continue
                    try:
                        self.cloud_client.post_frame(self.edge_config, camera.camera_id, preview)
                        self.last_errors.pop(camera.camera_id, None)
                    except Exception as exc:
                        self.last_errors[camera.camera_id] = str(exc)
                    last_sent = now
            except Exception as exc:
                self.last_errors[camera.camera_id] = str(exc)
            if not self._stop.is_set() and not stop_event.is_set():
                stop_event.wait(2)

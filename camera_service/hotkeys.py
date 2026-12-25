"""Windows-wide manual alert shortcuts for the local Evergreen desktop app."""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
import urllib.request


class ManualAlertHotkeys:
    """Handle Ctrl+1/2 followed by F or M without browser tab-shortcut conflicts."""

    def __init__(self, host: str, port: int):
        self.url = f"http://{host}:{port}/api/v1/manual-alerts"
        self._pending: tuple[int, float] | None = None
        self._lock = threading.Lock()
        self._callback = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if os.name != "nt" or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="EvergreenManualAlertHotkeys")
        self._thread.start()

    def _run(self) -> None:
        from ctypes import wintypes

        class KeyboardEvent(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hook_proc = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.POINTER(KeyboardEvent)
        )
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int, hook_proc, ctypes.c_void_p, wintypes.DWORD
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.POINTER(KeyboardEvent)
        ]

        def on_key(code, message, event_ptr):
            if code == 0 and message in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
                event = event_ptr.contents
                key = int(event.vkCode)
                ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
                shift = bool(user32.GetAsyncKeyState(0x10) & 0x8000)
                alt = bool(user32.GetAsyncKeyState(0x12) & 0x8000)
                if ctrl and not shift and not alt and key in (0x31, 0x32, 0x61, 0x62):
                    camera_number = 1 if key in (0x31, 0x61) else 2
                    with self._lock:
                        self._pending = (camera_number, time.monotonic() + 5.0)
                    return 1  # Prevent the browser's Ctrl+1/Ctrl+2 tab switch.

                alert_kind = {0x46: "fire", 0x4D: "money"}.get(key)
                if alert_kind:
                    with self._lock:
                        pending = self._pending
                        if pending and pending[1] >= time.monotonic():
                            self._pending = None
                        else:
                            pending = None
                            self._pending = None
                    if pending:
                        threading.Thread(
                            target=self._send_alert,
                            args=(pending[0], alert_kind),
                            daemon=True,
                            name="EvergreenManualAlertRequest",
                        ).start()
                        return 1
            return user32.CallNextHookEx(None, code, message, event_ptr)

        self._callback = hook_proc(on_key)
        hook = user32.SetWindowsHookExW(13, self._callback, kernel32.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
        if not hook:
            print("Could not start the Evergreen global keyboard shortcut listener.")
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        user32.UnhookWindowsHookEx(hook)

    def _send_alert(self, camera_number: int, alert_kind: str) -> None:
        payload = json.dumps({"camera_number": camera_number, "alert_type": alert_kind}).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                response.read()
        except Exception as exc:
            print(f"Manual {alert_kind} alert for camera {camera_number} failed: {exc}")

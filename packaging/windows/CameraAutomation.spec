# Evergreen PyInstaller spec.
# Bundle the runtime and available model assets into one manager-test EXE.

from pathlib import Path
import sysconfig
import os
from PyInstaller.utils.hooks import collect_submodules


block_cipher = None
project_root = Path(SPECPATH).resolve().parents[1]

datas = [
    ("../../camera_service/web/setup.html", "camera_service/web"),
    ("../../camera_service/web/favicon.ico", "camera_service/web"),
    ("../../camera_service/web/static", "camera_service/web/static"),
    ("../../config.example.yaml", "."),
]
for source, destination in [
    (project_root / "yolo11m.pt", "."),
    (project_root / "kaggle-model" / "scissors_yolo11m_960.pt", "kaggle-model"),
    (project_root / "models" / "fire_smoke_yolo26s.pt", "models"),
    (project_root / "models" / "cigarette_yolo11m.pt", "models"),
    (project_root / "models" / "inr_currency_yolov8n.pt", "models"),
]:
    if source.is_file():
        datas.append((str(source), destination))
binaries = []
# Recent torchvision wheels use a stable-ABI extension name that PyInstaller's
# default hook may not discover. Ultralytics needs its registered torchvision::nms op.
torchvision_extension = Path(sysconfig.get_paths()["purelib"]) / "torchvision" / "_C_stable.pyd"
if torchvision_extension.is_file():
    binaries.append((str(torchvision_extension), "torchvision"))
hiddenimports = [
    "camera_service.api",
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "ultralytics",
    "insightface.app",
    "onnxruntime.capi.onnxruntime_pybind11_state",
]

for package_name in ("insightface.app", "insightface.model_zoo", "insightface.utils"):
    hiddenimports += collect_submodules(package_name)

hiddenimports += collect_submodules("camera_service")

runtime_hooks = []
if os.environ.get("EVERGREEN_BUILD_CHANNEL", "review") == "review":
    runtime_hooks.append("packaging/windows/review_mode_hook.py")


a = Analysis(
    ["../../camera_service/launcher.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=runtime_hooks,
    excludes=[
        "tkinter",
        "tkinter.constants",
        "tkinter.filedialog",
        "tkinter.simpledialog",
        "tkinter.messagebox",
        "tkinter.colorchooser",
        "tkinter.commondialog",
        "tkinter.dnd",
        "tkinter.scrolledtext",
        "tkinter.tix",
        "tkinter.tix_hystub",
        "tkinter.ttk",
        "_tkinter",
        "PIL.ImageTk",
        "PIL.ImageQt",
        "config.yaml",
        ".env",
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        "data",
        "logs",
        "clips",
        "snapshots",
        "unknown",
        ".venv",
        ".venv311",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    exclude_binaries=False,
    name="Evergreen",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

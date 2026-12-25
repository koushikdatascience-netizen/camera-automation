from __future__ import annotations
import os
import sys
from pathlib import Path
from typing import Literal
import yaml
from pydantic import BaseModel, Field

class FeatureConfig(BaseModel):
    face_recognition: bool = False
    attendance: bool = False
    unknown_detection: bool = False
    unknown_person_detection: bool = False
    shoplifting: bool = True
    shoplifting_detection: bool = True
    object_security: bool = False
    # Persist the simple Evergreen setup choices. Dedicated trained models and
    # event logic are required before either detector can run.
    money_detection: bool = False
    fire_detection: bool = False

    @property
    def unknown_enabled(self) -> bool:
        return self.unknown_detection or self.unknown_person_detection

    @property
    def shoplifting_enabled(self) -> bool:
        return self.shoplifting or self.shoplifting_detection


class ObjectSecurityInferenceConfig(BaseModel):
    imgsz: int = 960
    confidence: float = 0.55


class ObjectSecurityRoiConfig(BaseModel):
    enabled: bool = False
    x1: int = 0
    y1: int = 0
    x2: int = 0
    y2: int = 0


class ObjectSecurityTilingConfig(BaseModel):
    enabled: bool = False
    tile_size: int = 640
    overlap: float = 0.20


class ObjectSecurityConfirmationConfig(BaseModel):
    enabled: bool = True
    window_frames: int = 5
    required_hits: int = 2
    minimum_confidence: float = 0.45


class ObjectSecurityAlertConfig(BaseModel):
    beep_enabled: bool = True
    beep_frequency: int = 880
    beep_duration_ms: int = 400
    cooldown_seconds: float = 15.0
    save_snapshot: bool = True


class ObjectSecurityConfig(BaseModel):
    enabled: bool = False
    object_classes: list[str] = Field(default_factory=lambda: ["scissors"])
    model_storage_dir: str = "data/models/object_security"
    inference: ObjectSecurityInferenceConfig = Field(default_factory=ObjectSecurityInferenceConfig)
    roi: ObjectSecurityRoiConfig = Field(default_factory=ObjectSecurityRoiConfig)
    tiling: ObjectSecurityTilingConfig = Field(default_factory=ObjectSecurityTilingConfig)
    confirmation: ObjectSecurityConfirmationConfig = Field(default_factory=ObjectSecurityConfirmationConfig)
    alert: ObjectSecurityAlertConfig = Field(default_factory=ObjectSecurityAlertConfig)

class AttendanceLine(BaseModel):
    x1: float; y1: float; x2: float; y2: float
    inside_side: Literal["positive","negative"] = "positive"
    min_crossing_displacement_px: float = 20.0

class RecognitionConfig(BaseModel):
    enabled: bool = True
    known_threshold: float = 0.55
    required_known_observations: int = 2
    minimum_face_quality: float = 0.25
    unknown_confirmation_seconds: float = 3.0
    max_recognition_attempts: int = 5
    known_recheck_seconds: float = 2.0

class EdgeConfig(BaseModel):
    edge_id: str = "local-edge-01"
    tenant_id: str = "demo-tenant"
    site_id: str = "demo-site"
    activation_required: bool = False
    activation_token: str = ""
    plan: str = "demo"
    license_cache_path: str = "data/license_cache.json"
    license_public_key: str = ""

class CloudSyncConfig(BaseModel):
    enabled: bool = False
    base_url: str = ""
    api_token: str = ""
    timeout_seconds: float = 10.0
    batch_size: int = 50
    interval_seconds: float = 15.0

class AlertConfig(BaseModel):
    whatsapp_enabled: bool = False
    whatsapp_recipients: list[str] = Field(default_factory=list)
    send_unknown_inside: bool = True
    send_crowd_alerts: bool = True
    send_long_break_alerts: bool = True

class EvidenceConfig(BaseModel):
    snapshot_enabled: bool = True
    clip_enabled: bool = False
    pre_event_seconds: int = 30
    post_event_seconds: int = 30

class SafetyDetectionConfig(BaseModel):
    # Dedicated, optionally replaceable checkpoints. Environment variables take
    # precedence so a site can deploy updated weights without editing YAML.
    fire_model: str = "models/fire_smoke_yolo26s.pt"
    smoking_model: str = "models/cigarette_yolo11m.pt"
    money_model: str = "models/inr_currency_yolov8n.pt"
    imgsz: int = 960
    gpu_imgsz: int = 1280
    confidence: dict[str, float] = Field(default_factory=lambda: {
        "fire": 0.55, "flame": 0.55, "smoke": 0.50,
        "lit_cigarette": 0.45, "bidi": 0.45, "cigarette": 0.45,
        "money": 0.60, "currency": 0.60,
    })
    persistence: dict[str, dict[str, int]] = Field(default_factory=lambda: {
        "fire": {"hits": 4, "window": 6}, "smoke": {"hits": 4, "window": 6},
        "smoking": {"hits": 4, "window": 6}, "money": {"hits": 5, "window": 8},
    })
    cooldown_seconds: dict[str, float] = Field(default_factory=lambda: {
        "fire": 20, "smoke": 20, "smoking": 20, "money": 20,
    })

class CameraConfig(BaseModel):
    camera_id: str
    name: str
    source_type: Literal["rtsp","file","webcam"] = "file"
    source: str
    enabled: bool = True
    fps: float = 6.0
    camera_role: Literal["ENTRANCE_EXIT","GENERAL","SECURITY","SHOPLIFTING"] = "GENERAL"
    features: FeatureConfig = Field(default_factory=FeatureConfig)
    attendance_line: AttendanceLine | None = None

class AppConfig(BaseModel):
    store_id: str = "store-1"
    database_path: str = "data/camera_automation.db"
    evidence_dir: str = "data/evidence"
    yolo_model: str = "yolo11m.pt"
    edge: EdgeConfig = Field(default_factory=EdgeConfig)
    cloud_sync: CloudSyncConfig = Field(default_factory=CloudSyncConfig)
    alerts: AlertConfig = Field(default_factory=AlertConfig)
    evidence: EvidenceConfig = Field(default_factory=EvidenceConfig)
    safety_detection: SafetyDetectionConfig = Field(default_factory=SafetyDetectionConfig)
    recognition: RecognitionConfig = Field(default_factory=RecognitionConfig)
    features: FeatureConfig = Field(default_factory=FeatureConfig)
    object_security: ObjectSecurityConfig = Field(default_factory=ObjectSecurityConfig)
    cameras: list[CameraConfig] = Field(default_factory=list)

def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))

def _runtime_base() -> Path:
    configured = os.environ.get("CAMERA_AUTOMATION_HOME")
    if configured:
        return Path(configured)
    if _is_frozen():
        return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Evergreen"
    return Path(".")

def _bundle_base() -> Path:
    if _is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(".")

def _resolve_under_base(value: str, base: Path) -> str:
    path = Path(value)
    if path.is_absolute():
        return str(path)
    return str(base / path)

def _resolve_loaded_config(config: AppConfig) -> AppConfig:
    # Manager-review EXEs are built with a runtime hook that opts into local
    # demo licensing, even if this machine has an older production config.
    if _is_frozen() and os.environ.get("SNAPKEY_REVIEW_BUILD") == "1":
        config.edge.activation_required = False

    runtime_base = _runtime_base()
    runtime_base.mkdir(parents=True, exist_ok=True)
    config.database_path = _resolve_under_base(config.database_path, runtime_base)
    config.evidence_dir = _resolve_under_base(config.evidence_dir, runtime_base)
    config.object_security.model_storage_dir = _resolve_under_base(config.object_security.model_storage_dir, runtime_base)
    config.edge.license_cache_path = _resolve_under_base(config.edge.license_cache_path, runtime_base)
    env_models = {
        "fire_model": "EVERGREEN_FIRE_MODEL",
        "smoking_model": "EVERGREEN_SMOKING_MODEL",
        "money_model": "EVERGREEN_MONEY_MODEL",
    }
    for field_name, env_name in env_models.items():
        value = os.environ.get(env_name, getattr(config.safety_detection, field_name))
        path = Path(value)
        if not path.is_absolute():
            bundled = _bundle_base() / path
            path = bundled if bundled.exists() else runtime_base / path
        setattr(config.safety_detection, field_name, str(path))
    Path(config.database_path).parent.mkdir(parents=True, exist_ok=True)
    Path(config.evidence_dir).mkdir(parents=True, exist_ok=True)

    model_path = Path(config.yolo_model)
    if not model_path.is_absolute():
        if _is_frozen() and model_path.name.lower() == "yolo11n.pt":
            model_path = Path("yolo11m.pt")
            config.yolo_model = str(model_path)
        bundled_model = _bundle_base() / model_path
        if bundled_model.exists():
            config.yolo_model = str(bundled_model)
        elif _is_frozen():
            bundled_fallback = _bundle_base() / "yolo11m.pt"
            if bundled_fallback.exists():
                config.yolo_model = str(bundled_fallback)
    return config

def load_config(path: str = "config.yaml") -> AppConfig:
    configured_path = os.environ.get("CAMERA_AUTOMATION_CONFIG")
    if configured_path:
        p = Path(configured_path)
    elif _is_frozen():
        runtime_config = _runtime_base() / "config.yaml"
        bundled_config = _bundle_base() / path
        bundled_example = _bundle_base() / "config.example.yaml"
        p = runtime_config if runtime_config.exists() else bundled_config
        if not p.exists() and bundled_example.exists():
            p = bundled_example
    else:
        p=Path(path)
    if not p.exists():
        return _resolve_loaded_config(AppConfig())
    with p.open("r",encoding="utf-8") as f:
        return _resolve_loaded_config(AppConfig.model_validate(yaml.safe_load(f) or {}))

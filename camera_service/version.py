"""Version embedded in Evergreen builds."""

try:
    from camera_service._build_version import APP_VERSION
except ImportError:
    APP_VERSION = "1.0.1"

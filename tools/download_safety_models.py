"""Download the reviewed public detector weights used by Windows releases."""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"
WEIGHTS = {
    "fire_smoke_yolo26s.pt": (
        "https://huggingface.co/Beehzod/yolov26-fire-smoke-detection/resolve/main/best.pt",
        "283c996482e26013f6e60559ad25c49f38f3aa9937961c8c33aaa7d0fc8d1d59",
    ),
    "cigarette_yolo11m.pt": (
        "https://huggingface.co/Beehzod/best_smoke_cigarette-detection/resolve/main/best.pt",
        "1d69b30f6a3b76112f1cdbff6dc3951a977dfb2828c9a9a756953e895f5d3d2d",
    ),
    "inr_currency_yolov8n.pt": (
        "https://huggingface.co/Rathnavelu/indian-currency-cnn-yolo/resolve/main/yolov8n_currency_best.pt",
        "11954a9057daabc689ab0cf3e7f14a0b28e5d828195033c36c7997f618849083",
    ),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    MODELS.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in WEIGHTS.items():
        target = MODELS / name
        if target.is_file() and sha256(target) == expected:
            print(f"Verified cached model: {name}")
            continue
        temporary = target.with_suffix(target.suffix + ".download")
        print(f"Downloading {name}")
        request = urllib.request.Request(url, headers={"User-Agent": "EvergreenReleaseBuilder/1"})
        with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        actual = sha256(temporary)
        if actual != expected:
            temporary.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 mismatch for {name}: {actual}")
        temporary.replace(target)
    print("All release detector weights verified.")


if __name__ == "__main__":
    main()

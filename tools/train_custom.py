"""Fine-tune a YOLO26s detector on CCTV images, including hard negatives.

Prepare a standard Ultralytics detection dataset YAML, then run:
    python tools/train_custom.py --data path/to/data.yaml

Images with no target objects are valid negatives. Add an empty matching .txt
file in labels/ for every negative image (receipts, orange clothing, steam,
glare, lamps, empty counters). Do not label these backgrounds as objects.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from ultralytics import YOLO


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, help="Ultralytics dataset YAML")
    parser.add_argument("--model", default="yolo26s.pt", help="Starting YOLO26 checkpoint")
    parser.add_argument("--device", default=None, help="Optional device, e.g. 0 or cpu")
    parser.add_argument("--project", default="runs/evergreen", help="Output folder")
    parser.add_argument("--name", default="cctv-hard-negative", help="Run name")
    args = parser.parse_args()

    data = Path(args.data).expanduser().resolve()
    if not data.is_file():
        parser.error(f"Dataset YAML not found: {data}")

    model = YOLO(args.model)
    model.train(
        data=str(data),
        imgsz=960,
        epochs=100,
        patience=20,
        cos_lr=True,
        flipud=0.0,
        device=args.device,
        project=args.project,
        name=args.name,
    )


if __name__ == "__main__":
    main()

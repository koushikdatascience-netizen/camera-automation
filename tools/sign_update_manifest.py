"""Create an Ed25519 signed Evergreen Windows release manifest."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def canonical_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--release-notes", default="")
    parser.add_argument("--base-url", default="https://camera.snapkey.ai")
    parser.add_argument("--output", default="release-manifest.json", type=Path)
    args = parser.parse_args()
    private_key_b64 = os.environ.get("CAMERA_UPDATE_SIGNING_PRIVATE_KEY", "").strip()
    if not private_key_b64:
        parser.error("CAMERA_UPDATE_SIGNING_PRIVATE_KEY is required")
    if not args.installer.is_file():
        parser.error(f"Installer not found: {args.installer}")
    digest = hashlib.sha256()
    with args.installer.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    build_id = args.build_id.lower()
    payload = {
        "channel": "stable",
        "platform": "windows-x64",
        "version": args.version,
        "build_id": build_id,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "installer_url": f"{args.base_url.rstrip('/')}/v1/edge-updates/{args.version}/installer?build_id={build_id}",
        "sha256": digest.hexdigest(),
        "size_bytes": args.installer.stat().st_size,
        "release_notes": args.release_notes[:4000],
    }
    private_key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key_b64))
    document = {"manifest": payload, "signature": base64.b64encode(private_key.sign(canonical_json(payload))).decode("ascii")}
    args.output.write_text(json.dumps(document, sort_keys=True, indent=2), encoding="utf-8")
    print(f"Signed Evergreen {args.version} manifest: {args.output}")


if __name__ == "__main__":
    main()

"""Generate the one-time Ed25519 key used to sign Evergreen release manifests."""
from __future__ import annotations

import argparse
import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-key-file", default="data/evergreen_update_signing_private.key")
    args = parser.parse_args()
    path = Path(args.private_key_file)
    if path.exists():
        parser.error(f"Refusing to overwrite existing private key: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    private_key = Ed25519PrivateKey.generate()
    private = base64.b64encode(private_key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )).decode("ascii")
    public = base64.b64encode(private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )).decode("ascii")
    path.write_text(private, encoding="ascii")
    print(f"Private key saved locally: {path}")
    print(f"Public key (embed in updater): {public}")
    print("Never commit or share the private key. Configure it as GitHub production secret CAMERA_UPDATE_SIGNING_PRIVATE_KEY.")


if __name__ == "__main__":
    main()

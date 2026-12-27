# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Release tooling: signing key and signed update manifest.

Usage::

    python -m steam_game_farmer.release keygen
    python -m steam_game_farmer.release manifest \\
        --version 0.2.0 --url https://example.com/steam_game_farmer-0.2.0.whl \\
        --file dist/steam_game_farmer-0.2.0-py3-none-any.whl"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

KEY_FILE = Path("update_key.pem")
MANIFEST_FILE = Path("latest.json")


def load_private_key(path: Path):
    try:
        return ECC.import_key(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"Signing key not found: {path} ({exc})") from exc


def keygen(path: Path = KEY_FILE) -> int:
    if path.exists():
        raise SystemExit(f"Refusing to overwrite the existing key: {path}")
    key = ECC.generate(curve="Ed25519")
    path.write_text(key.export_key(format="PEM"), encoding="utf-8")
    path.chmod(0o600)
    print(f"Private key written to {path} (never commit or share it).")
    print("Public key for steam_game_farmer.updater.PUBLIC_KEY:")
    print(key.public_key().export_key(format="OpenSSH"))
    return 0


def build_manifest(
    version: str,
    url: str,
    artifact: Path,
    key_path: Path = KEY_FILE,
    output: Path = MANIFEST_FILE,
    notes: str = "",
) -> Path:
    key = load_private_key(key_path)
    data = {
        "version": version,
        "url": url,
        "sha256": hashlib.sha256(Path(artifact).read_bytes()).hexdigest(),
        "notes": notes,
    }
    payload = json.dumps(data, indent=2).encode("utf-8")
    signature = eddsa.new(key, "rfc8032").sign(payload)

    Path(output).write_bytes(payload)
    Path(str(output) + ".sig").write_text(
        base64.b64encode(signature).decode("ascii") + "\n", encoding="ascii"
    )
    print(f"Wrote {output} and {output}.sig for version {version}.")
    return Path(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m steam_game_farmer.release",
        description="Signing key and update manifest helpers.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    keygen_parser = subparsers.add_parser("keygen", help="create the signing key")
    keygen_parser.add_argument("--key", type=Path, default=KEY_FILE)

    manifest_parser = subparsers.add_parser(
        "manifest", help="create and sign latest.json"
    )
    manifest_parser.add_argument("--version", required=True)
    manifest_parser.add_argument("--url", required=True, help="https download URL")
    manifest_parser.add_argument("--file", type=Path, required=True, help="release artifact")
    manifest_parser.add_argument("--key", type=Path, default=KEY_FILE)
    manifest_parser.add_argument("--output", type=Path, default=MANIFEST_FILE)
    manifest_parser.add_argument("--notes", default="")

    args = parser.parse_args(argv)
    if args.command == "keygen":
        return keygen(args.key)
    build_manifest(
        args.version,
        args.url,
        args.file,
        key_path=args.key,
        output=args.output,
        notes=args.notes,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

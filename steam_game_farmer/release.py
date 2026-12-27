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

from .i18n import language_name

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
    url: str = "",
    artifact: Path | None = None,
    key_path: Path = KEY_FILE,
    output: Path = MANIFEST_FILE,
    notes: str = "",
    artifacts: dict[str, tuple[Path, str]] | None = None,
) -> Path:
    key = load_private_key(key_path)
    data = {"version": version, "notes": notes}
    if artifacts:
        data["artifacts"] = {
            kind: {
                "url": artifact_url,
                "sha256": hashlib.sha256(Path(file_path).read_bytes()).hexdigest(),
            }
            for kind, (file_path, artifact_url) in artifacts.items()
        }
        # Older app versions only understand the single top-level artifact,
        # so keep those fields pointing at the first one.
        # TODO(0.9.3): remove the legacy fields once every distributed build
        # (AppImage and Windows) has been updated - both are released
        # together from now on, so one more release is enough.
        _first_kind, (first_file, first_url) = next(iter(artifacts.items()))
        data["url"] = first_url
        data["sha256"] = hashlib.sha256(Path(first_file).read_bytes()).hexdigest()
    else:
        if artifact is None:
            raise SystemExit("No artifact given")
        data["url"] = url
        data["sha256"] = hashlib.sha256(Path(artifact).read_bytes()).hexdigest()
    payload = json.dumps(data, indent=2).encode("utf-8")
    signature = eddsa.new(key, "rfc8032").sign(payload)

    Path(output).write_bytes(payload)
    Path(str(output) + ".sig").write_text(
        base64.b64encode(signature).decode("ascii") + "\n", encoding="ascii"
    )
    print(f"Wrote {output} and {output}.sig for version {version}.")
    return Path(output)


def build_translation_index(
    directory: Path, base_url: str, output: Path
) -> Path:
    """Write an index.json from the .po files in a directory.

    The author and language name come from each file's header
    (Last-Translator / Language), so the download list shows them.
    """
    from .i18n import header_value_from_text, parse_po

    entries = []
    for po_file in sorted(Path(directory).glob("*.po")):
        try:
            header = parse_po(po_file.read_text(encoding="utf-8")).get("", "")
        except OSError:
            continue
        language = header_value_from_text(header, "Language") or po_file.stem
        entry = {
            "language": language,
            "name": language_name(language),
            "url": f"{base_url.rstrip('/')}/{po_file.name}",
            "version": 1,
        }
        author = header_value_from_text(header, "Last-Translator")
        if author:
            entry["author"] = author
        entries.append(entry)

    payload = {"translations": entries}
    Path(output).write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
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
    manifest_parser.add_argument("--url", help="https download URL")
    manifest_parser.add_argument("--file", type=Path, help="release artifact")
    manifest_parser.add_argument(
        "--artifact",
        action="append",
        default=[],
        metavar="KIND=FILE=URL",
        help=(
            "one artifact of the release, repeatable "
            "(e.g. appimage=dist/App.AppImage=https://.../App.AppImage)"
        ),
    )
    manifest_parser.add_argument("--key", type=Path, default=KEY_FILE)
    manifest_parser.add_argument("--output", type=Path, default=MANIFEST_FILE)
    manifest_parser.add_argument("--notes", default="")

    index_parser = subparsers.add_parser(
        "index", help="build translations/index.json from .po files"
    )
    index_parser.add_argument(
        "--dir", type=Path, required=True, help="folder with <lang>.po files"
    )
    index_parser.add_argument(
        "--base-url", required=True, help="where the .po files will be served"
    )
    index_parser.add_argument("--output", type=Path, default=Path("index.json"))

    args = parser.parse_args(argv)
    if args.command == "keygen":
        return keygen(args.key)
    if args.command == "index":
        output = build_translation_index(args.dir, args.base_url, args.output)
        print(f"Wrote {output}")
        return 0
    if args.artifact:
        artifacts = {}
        for value in args.artifact:
            kind, rest = value.split("=", 1)
            file_name, artifact_url = rest.split("=", 1)
            artifacts[kind] = (Path(file_name), artifact_url)
        build_manifest(
            args.version,
            key_path=args.key,
            output=args.output,
            notes=args.notes,
            artifacts=artifacts,
        )
    else:
        if not args.url or not args.file:
            parser.error("give --file and --url, or --artifact KIND=FILE=URL")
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

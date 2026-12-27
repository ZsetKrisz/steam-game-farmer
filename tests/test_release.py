# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import hashlib
from pathlib import Path

from steam_game_farmer.release import build_manifest, keygen
from steam_game_farmer.updater import parse_manifest


def test_keygen_and_manifest_roundtrip(tmp_path: Path, capsys) -> None:
    key_path = tmp_path / "update_key.pem"
    assert keygen(key_path) == 0
    output = capsys.readouterr().out
    public_key = next(
        line for line in output.splitlines() if line.startswith("ssh-ed25519")
    )

    artifact = tmp_path / "steam_game_farmer-0.2.0.whl"
    artifact.write_bytes(b"payload")
    manifest_path = tmp_path / "latest.json"

    build_manifest(
        "0.2.0",
        "https://example.com/steam_game_farmer-0.2.0.whl",
        artifact,
        key_path=key_path,
        output=manifest_path,
    )

    payload = manifest_path.read_bytes()
    signature = Path(str(manifest_path) + ".sig").read_text(encoding="utf-8").strip()
    info = parse_manifest(payload, signature, public_key)

    assert info.version == "0.2.0"
    assert info.sha256 == hashlib.sha256(b"payload").hexdigest()


def test_keygen_refuses_to_overwrite(tmp_path: Path) -> None:
    key_path = tmp_path / "update_key.pem"
    key_path.write_text("existing")

    try:
        keygen(key_path)
    except SystemExit as exc:
        assert "Refusing" in str(exc)
    else:
        raise AssertionError("keygen should refuse to overwrite a key")


def test_build_translation_index(tmp_path: Path) -> None:
    import json

    from steam_game_farmer.release import build_translation_index

    translations = tmp_path / "translations"
    translations.mkdir()
    (translations / "hu.po").write_text(
        'msgid ""\nmsgstr ""\n'
        '"Language: hu\\n"\n'
        '"Last-Translator: Someone <someone@example.com>\\n"\n\n'
        'msgid "Stop"\nmsgstr "Leállítás"\n',
        encoding="utf-8",
    )
    (translations / "de.po").write_text(
        'msgid ""\nmsgstr ""\n"Language: de\\n"\n\n'
        'msgid "Stop"\nmsgstr "Stopp"\n',
        encoding="utf-8",
    )

    output = build_translation_index(
        translations, "https://example.com/translations", tmp_path / "index.json"
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    entries = {entry["language"]: entry for entry in payload["translations"]}
    assert entries["hu"]["author"] == "Someone <someone@example.com>"
    assert entries["hu"]["url"] == "https://example.com/translations/hu.po"
    assert "author" not in entries["de"]

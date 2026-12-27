# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import base64
import hashlib
import json
import sys
from pathlib import Path

import pytest
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

from steam_game_farmer.updater import (
    UpdateError,
    UpdateInfo,
    download_update,
    is_newer,
    parse_manifest,
    parse_version,
    update_due,
)

KEY = ECC.generate(curve="Ed25519")
KEY_TEXT = KEY.public_key().export_key(format="OpenSSH")


def signed_manifest(data: dict, key=KEY) -> tuple[bytes, str]:
    payload = json.dumps(data).encode()
    signature = eddsa.new(key, "rfc8032").sign(payload)
    return payload, base64.b64encode(signature).decode()


def test_parse_version() -> None:
    assert parse_version("0.2.1") == (0, 2, 1)
    assert parse_version("v1.10") == (1, 10)
    assert parse_version("2") == (2,)
    assert parse_version("") == (0,)


def test_is_newer() -> None:
    assert is_newer("0.2.0", "0.1.0")
    assert is_newer("1.0.0", "0.9.9")
    assert not is_newer("0.1.0", "0.1.0")
    assert not is_newer("0.1.0", "0.2.0")


def test_update_due() -> None:
    assert update_due(0, 0)
    assert update_due(1000, 100, now=1100)
    assert not update_due(1000, 100, now=1050)


def test_parse_manifest_roundtrip() -> None:
    payload, signature = signed_manifest(
        {
            "version": "0.2.0",
            "url": "https://example.com/steam_game_farmer-0.2.0.whl",
            "sha256": "a" * 64,
            "notes": "Fixes",
        }
    )

    info = parse_manifest(payload, signature, KEY_TEXT)

    assert info.version == "0.2.0"
    assert info.notes == "Fixes"


def test_parse_manifest_rejects_wrong_key() -> None:
    payload, signature = signed_manifest(
        {"version": "0.2.0", "url": "https://x/y", "sha256": "a" * 64}
    )
    other = ECC.generate(curve="Ed25519").public_key().export_key(format="OpenSSH")

    with pytest.raises(UpdateError, match="signature"):
        parse_manifest(payload, signature, other)


def test_parse_manifest_rejects_tampering() -> None:
    payload, signature = signed_manifest(
        {"version": "0.2.0", "url": "https://x/y", "sha256": "a" * 64}
    )
    tampered = payload.replace(b"0.2.0", b"0.3.0")

    with pytest.raises(UpdateError, match="signature"):
        parse_manifest(tampered, signature, KEY_TEXT)


@pytest.mark.parametrize(
    "data",
    [
        {"version": "0.2.0"},
        {"version": "0.2.0", "url": "http://insecure/y", "sha256": "a" * 64},
        {"version": "", "url": "https://x/y", "sha256": "a" * 64},
    ],
)
def test_parse_manifest_rejects_invalid(data) -> None:
    payload, signature = signed_manifest(data)
    with pytest.raises(UpdateError):
        parse_manifest(payload, signature, KEY_TEXT)


def test_parse_manifest_requires_key() -> None:
    payload, signature = signed_manifest({"version": "1"})
    with pytest.raises(UpdateError, match="signing key"):
        parse_manifest(payload, signature, " ")


class FakeResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        pass

    def iter_content(self, chunk_size: int):
        for index in range(0, len(self.content), chunk_size):
            yield self.content[index : index + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSession:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def get(self, url, stream=False, timeout=None):
        return FakeResponse(self.content)


def test_check_for_update_uses_mirrors(monkeypatch) -> None:
    from steam_game_farmer import updater

    available = {
        "https://mirror.example/latest.json": UpdateInfo("0.2.0", "https://x/a.whl", "a" * 64),
        "https://primary.example/latest.json": UpdateInfo("0.3.0", "https://x/b.whl", "b" * 64),
    }

    def fake_fetch(url, key=""):
        if url not in available:
            raise UpdateError(f"down: {url}")
        return available[url]

    monkeypatch.setattr(updater, "fetch_manifest", fake_fetch)

    info = updater.check_for_update(
        "https://down.example/latest.json,https://mirror.example/latest.json,https://primary.example/latest.json",
        current_version="0.1.0",
    )

    assert info.version == "0.3.0"


def test_check_for_update_all_mirrors_fail(monkeypatch) -> None:
    from steam_game_farmer import updater

    def fake_fetch(url, key=""):
        raise UpdateError("down")

    monkeypatch.setattr(updater, "fetch_manifest", fake_fetch)

    with pytest.raises(UpdateError, match="down"):
        updater.check_for_update("https://a.example/latest.json,https://b.example/latest.json")


def test_check_for_update_returns_none_when_current(monkeypatch) -> None:
    from steam_game_farmer import updater

    monkeypatch.setattr(
        updater,
        "fetch_manifest",
        lambda url, key="": UpdateInfo("0.1.0", "https://x/a.whl", "a" * 64),
    )

    assert updater.check_for_update("https://a.example/latest.json", "0.1.0") is None


def test_download_update_verifies_checksum(tmp_path: Path) -> None:
    content = b"release artifact"
    info = UpdateInfo(
        version="0.2.0",
        url="https://example.com/files/steam_game_farmer-0.2.0.whl",
        sha256=hashlib.sha256(content).hexdigest(),
    )

    path = download_update(info, tmp_path / "updates", session=FakeSession(content))

    assert path == tmp_path / "updates" / "steam_game_farmer-0.2.0.whl"
    assert path.read_bytes() == content


def test_download_update_rejects_bad_checksum(tmp_path: Path) -> None:
    info = UpdateInfo(
        version="0.2.0", url="https://example.com/file.whl", sha256="0" * 64
    )

    with pytest.raises(UpdateError, match="checksum"):
        download_update(info, tmp_path / "updates", session=FakeSession(b"evil"))

    assert not (tmp_path / "updates" / "file.whl").exists()


def test_install_type_appimage(monkeypatch) -> None:
    from steam_game_farmer.updater import install_type

    monkeypatch.setenv("APPIMAGE", "/tmp/Steam_Game_Farmer.AppImage")
    assert install_type() == "appimage"


def test_install_type_windows_frozen(monkeypatch) -> None:
    from steam_game_farmer.updater import install_type

    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.platform", "win32")
    assert install_type() == "windows"


def test_install_type_source(monkeypatch) -> None:
    from steam_game_farmer.updater import install_type

    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delattr("sys.frozen", raising=False)
    assert install_type() == "source"


def test_install_type_package(monkeypatch) -> None:
    from steam_game_farmer.updater import install_type

    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delattr("sys.frozen", raising=False)
    monkeypatch.setattr("sys.prefix", "/usr")
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(
        "steam_game_farmer.updater.Path",
        lambda *_args: Path("/usr/lib/python3.14/site-packages/steam_game_farmer/updater.py"),
    )
    assert install_type() == "package"


def test_self_install_supported() -> None:
    from steam_game_farmer.updater import self_install_supported

    assert self_install_supported("appimage", Path("Steam_Game_Farmer.AppImage"))
    assert not self_install_supported("appimage", Path("update.whl"))
    assert self_install_supported("windows", Path("SteamGameFarmer-win64.zip"))
    assert not self_install_supported("windows", Path("update.whl"))
    assert not self_install_supported("package", Path("x.AppImage"))
    assert not self_install_supported("source", Path("x.zip"))


def test_install_appimage_swaps_files(tmp_path: Path) -> None:
    from steam_game_farmer.updater import install_appimage

    current = tmp_path / "Steam_Game_Farmer.AppImage"
    current.write_bytes(b"old version")
    artifact = tmp_path / "download" / "Steam_Game_Farmer_new.AppImage"
    artifact.parent.mkdir()
    artifact.write_bytes(b"new version")

    backup = install_appimage(artifact, current)

    assert current.read_bytes() == b"new version"
    assert backup.read_bytes() == b"old version"
    if sys.platform != "win32":
        # Windows has no executable bit (chmod only toggles read-only there).
        assert current.stat().st_mode & 0o111
    assert not artifact.exists()


def test_install_appimage_restores_on_failure(tmp_path: Path, monkeypatch) -> None:
    from steam_game_farmer import updater

    current = tmp_path / "Steam_Game_Farmer.AppImage"
    current.write_bytes(b"old version")
    artifact = tmp_path / "new.AppImage"
    artifact.write_bytes(b"new version")

    real_replace = updater.os.replace
    calls = {"count": 0}

    def flaky_replace(source, target):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("disk full")
        return real_replace(source, target)

    monkeypatch.setattr(updater.os, "replace", flaky_replace)

    with pytest.raises(OSError):
        updater.install_appimage(artifact, current)

    assert current.read_bytes() == b"old version"


def test_write_windows_update_script(tmp_path: Path) -> None:
    import zipfile

    from steam_game_farmer.updater import write_windows_update_script

    install_dir = tmp_path / "Steam Game Farmer"
    install_dir.mkdir()
    (install_dir / "Steam Game Farmer.exe").write_bytes(b"old")

    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as archive_file:
        archive_file.writestr("Steam Game Farmer/Steam Game Farmer.exe", b"new")
        archive_file.writestr("Steam Game Farmer/_internal/data.txt", b"data")

    script = write_windows_update_script(
        archive, install_dir, "Steam Game Farmer.exe"
    )

    staging = tmp_path / "Steam Game Farmer.new"
    assert (staging / "Steam Game Farmer.exe").read_bytes() == b"new"
    content = script.read_text(encoding="utf-8")
    assert str(staging) in content
    assert str(install_dir) in content
    assert "goto wait" in content


def test_cleanup_appimage_backup(tmp_path: Path) -> None:
    from steam_game_farmer.updater import cleanup_appimage_backup

    current = tmp_path / "Steam_Game_Farmer.AppImage"
    current.write_bytes(b"new")
    backup = tmp_path / "Steam_Game_Farmer.AppImage.old"
    backup.write_bytes(b"old")

    cleanup_appimage_backup(current)

    assert current.exists()
    assert not backup.exists()
    # no backup: must not raise
    cleanup_appimage_backup(current)


def test_windows_update_script_cleans_up(tmp_path: Path) -> None:
    import zipfile

    from steam_game_farmer.updater import write_windows_update_script

    install_dir = tmp_path / "Steam Game Farmer"
    install_dir.mkdir()
    (install_dir / "Steam Game Farmer.exe").write_bytes(b"old")

    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as archive_file:
        archive_file.writestr("Steam Game Farmer/Steam Game Farmer.exe", b"new")

    script = write_windows_update_script(archive, install_dir, "Steam Game Farmer.exe")

    content = script.read_text(encoding="utf-8")
    assert "del" in content and "%~f0" in content  # the helper removes itself
    assert not archive.exists()  # the archive is deleted after extraction


def test_write_windows_update_script_rejects_unsafe_paths(tmp_path: Path) -> None:
    import zipfile

    from steam_game_farmer.updater import UpdateError, write_windows_update_script

    install_dir = tmp_path / "Steam Game Farmer"
    install_dir.mkdir()
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as archive_file:
        archive_file.writestr("../../evil.txt", b"boom")

    with pytest.raises(UpdateError, match="unsafe path"):
        write_windows_update_script(archive, install_dir, "Steam Game Farmer.exe")


def test_write_windows_update_script_rejects_zip_bombs(tmp_path: Path, monkeypatch) -> None:
    import zipfile

    from steam_game_farmer import updater

    install_dir = tmp_path / "Steam Game Farmer"
    install_dir.mkdir()
    archive = tmp_path / "big.zip"
    with zipfile.ZipFile(archive, "w") as archive_file:
        archive_file.writestr("Steam Game Farmer/big.bin", b"x" * 4096)

    monkeypatch.setattr(updater, "MAX_UPDATE_SIZE", 1024)
    with pytest.raises(updater.UpdateError, match="too large"):
        updater.write_windows_update_script(archive, install_dir, "Steam Game Farmer.exe")


def test_parse_manifest_with_multiple_artifacts() -> None:
    payload, signature = signed_manifest(
        {
            "version": "0.9.3",
            "artifacts": {
                "appimage": {"url": "https://x/app.AppImage", "sha256": "a" * 64},
                "windows": {"url": "https://x/win.zip", "sha256": "b" * 64},
                "wheel": {"url": "https://x/pkg.whl", "sha256": "c" * 64},
            },
        }
    )

    info = parse_manifest(payload, signature, KEY_TEXT)

    assert set(info.artifacts) == {"appimage", "windows", "wheel"}
    assert info.for_install("appimage").url == "https://x/app.AppImage"
    assert info.for_install("windows").url == "https://x/win.zip"
    assert info.for_install("source").url == "https://x/pkg.whl"
    # unknown type falls back to the first artifact
    assert info.for_install("unknown").url == "https://x/app.AppImage"


def test_parse_manifest_artifact_fallback() -> None:
    payload, signature = signed_manifest(
        {
            "version": "1.0",
            "artifacts": {"appimage": {"url": "https://x/app.AppImage", "sha256": "a" * 64}},
        }
    )
    info = parse_manifest(payload, signature, KEY_TEXT)
    assert info.for_install("windows").url == "https://x/app.AppImage"


def test_download_update_picks_the_artifact_for_the_install(monkeypatch, tmp_path) -> None:
    from steam_game_farmer import updater

    content = b"windows build"
    info = UpdateInfo(
        version="1.0",
        artifacts={
            "appimage": updater.Artifact("https://x/app.AppImage", "a" * 64),
            "windows": updater.Artifact(
                "https://x/win.zip", hashlib.sha256(content).hexdigest()
            ),
        },
    )

    class Session:
        def __init__(self) -> None:
            self.urls = []

        def get(self, url, stream=False, timeout=None):
            self.urls.append(url)
            return FakeResponse(content)

    session = Session()
    path = download_update(info, tmp_path, session=session, kind="windows")

    assert session.urls == ["https://x/win.zip"]
    assert path.read_bytes() == content

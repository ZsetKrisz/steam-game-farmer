# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Update checking with a signed manifest.

The server hosts a ``latest.json`` file (version, download URL, sha256)
and a ``latest.json.sig`` Ed25519 signature next to it. The application
only accepts a manifest verified with the embedded public key, and
compares the downloaded file against the sha256 it contains."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import requests
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

from . import __version__
from .errors import IdleMasterError

MANIFEST_NAME = "latest.json"
SIGNATURE_SUFFIX = ".sig"
MAX_MANIFEST_SIZE = 64 * 1024

# Public key printed by `python -m steam_game_farmer.release keygen`
# (OpenSSH format, e.g. "ssh-ed25519 AAAA...").
# Leaving it empty disables the update check.
PUBLIC_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHKqdfUW9bvUgtca8mFFfx92EnXVp/X1leyCZqdXrkUY"
)


class UpdateError(IdleMasterError):
    """The update cannot be checked or downloaded."""


@dataclass
class Artifact:
    """One downloadable file of a release."""

    url: str
    sha256: str


@dataclass
class UpdateInfo:
    version: str
    url: str = ""
    sha256: str = ""
    notes: str = ""
    artifacts: dict[str, Artifact] = field(default_factory=dict)

    def for_install(self, kind: str) -> Artifact | None:
        """The artifact that fits an install type (appimage/windows/...)."""
        if self.artifacts:
            preferred = {
                "appimage": ("appimage",),
                "windows": ("windows", "wheel"),
                "package": ("wheel",),
                "source": ("wheel",),
            }.get(kind, ())
            for name in preferred:
                if name in self.artifacts:
                    return self.artifacts[name]
            return next(iter(self.artifacts.values()), None)
        if self.url:
            return Artifact(self.url, self.sha256)
        return None


def parse_version(value: str) -> tuple[int, ...]:
    """`0.2.1` / `v0.2.1` / `0.2.1-beta` -> comparable numbers."""
    parts = []
    for chunk in value.strip().lstrip("v").split("."):
        digits = "".join(character for character in chunk if character.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(remote: str, current: str) -> bool:
    return parse_version(remote) > parse_version(current)


def public_key(key: str = ""):
    key = (key or PUBLIC_KEY).strip()
    if not key:
        raise UpdateError("No update signing key is configured.")
    try:
        return ECC.import_key(key)
    except (ValueError, TypeError, IndexError) as exc:
        raise UpdateError("The update signing key is invalid.") from exc


def verify_manifest(payload: bytes, signature_b64: str, key: str = "") -> dict:
    """Verify the signature and return the manifest contents."""
    key = public_key(key)
    try:
        signature = base64.b64decode(signature_b64, validate=True)
        eddsa.new(key, "rfc8032").verify(payload, signature)
    except (ValueError, TypeError) as exc:
        raise UpdateError("Invalid update signature.") from exc
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise UpdateError("Invalid update manifest.") from exc
    if not isinstance(data, dict):
        raise UpdateError("Invalid update manifest.")
    return data


def _check_url(url: str) -> None:
    parsed = urlparse(url)
    local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise UpdateError("The update URL must use https.")


def parse_manifest(payload: bytes, signature: str, key: str = "") -> UpdateInfo:
    data = verify_manifest(payload, signature, key)
    version = str(data.get("version") or "")
    notes = str(data.get("notes") or "")
    if not version:
        raise UpdateError("The update manifest is incomplete.")

    artifacts: dict[str, Artifact] = {}
    raw_artifacts = data.get("artifacts")
    if isinstance(raw_artifacts, dict):
        for name, item in raw_artifacts.items():
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "")
            sha256 = str(item.get("sha256") or "").lower()
            if not url or not sha256:
                continue
            _check_url(url)
            artifacts[str(name)] = Artifact(url=url, sha256=sha256)

    if artifacts:
        first = next(iter(artifacts.values()))
        return UpdateInfo(
            version=version,
            url=first.url,
            sha256=first.sha256,
            notes=notes,
            artifacts=artifacts,
        )

    url = str(data.get("url") or "")
    sha256 = str(data.get("sha256") or "").lower()
    if not url or not sha256:
        raise UpdateError("The update manifest is incomplete.")
    _check_url(url)
    return UpdateInfo(version=version, url=url, sha256=sha256, notes=notes)


def fetch_manifest(
    manifest_url: str, key: str = "", session: requests.Session | None = None
) -> UpdateInfo:
    session = session or requests.Session()
    try:
        response = session.get(manifest_url, timeout=20)
        response.raise_for_status()
        signature = session.get(manifest_url + SIGNATURE_SUFFIX, timeout=20)
        signature.raise_for_status()
    except requests.RequestException as exc:
        raise UpdateError(f"Could not reach the update server: {exc}") from exc

    if len(response.content) > MAX_MANIFEST_SIZE:
        raise UpdateError("The update manifest is too large.")
    return parse_manifest(response.content, signature.text.strip(), key)


INSTALL_TYPES = ("appimage", "windows", "package", "source")


def install_type() -> str:
    """How this copy was installed.

    - ``appimage``: running from an AppImage ($APPIMAGE is set)
    - ``windows``: a frozen Windows build (the exe next to _internal)
    - ``package``: installed by a distro package manager (system Python)
    - ``source``: a source checkout or a pip/virtualenv install
    """
    if os.environ.get("APPIMAGE"):
        return "appimage"
    if getattr(sys, "frozen", False):
        return "windows" if sys.platform == "win32" else "appimage"

    package_dir = Path(__file__).resolve().parent
    parts = package_dir.parts
    if (
        ("site-packages" in parts or "dist-packages" in parts)
        and sys.prefix in ("/usr", "/usr/local")
        and sys.platform != "win32"
    ):
        return "package"
    return "source"


APPIMAGE_SUFFIXES = (".appimage",)
MAX_UPDATE_SIZE = 2 * 1024 * 1024 * 1024  # 2 GB uncompressed
WINDOWS_ARCHIVE_SUFFIXES = (".zip",)


def self_install_supported(kind: str, artifact: Path) -> bool:
    """Whether this install type can update itself from the artifact."""
    name = Path(artifact).name.lower()
    if kind == "appimage":
        return name.endswith(APPIMAGE_SUFFIXES)
    if kind == "windows":
        return name.endswith(WINDOWS_ARCHIVE_SUFFIXES)
    return False


def install_appimage(artifact: Path, current: Path) -> Path:
    """Replace the running AppImage with the downloaded one.

    A running executable cannot be overwritten, but it can be renamed, so the
    old file is moved aside first. Returns the backup path.
    """
    artifact = Path(artifact)
    current = Path(current)
    artifact.chmod(0o755)
    backup = current.with_name(current.name + ".old")
    backup.unlink(missing_ok=True)
    os.replace(current, backup)
    try:
        os.replace(artifact, current)
    except OSError:
        os.replace(backup, current)
        raise
    return backup


def restart_appimage(path: Path) -> None:
    """Replace this process with the (new) AppImage."""
    os.execv(str(path), [str(path), *sys.argv[1:]])


def cleanup_appimage_backup(current: Path) -> None:
    """Remove the previous AppImage left behind by install_appimage()."""
    try:
        Path(str(current) + ".old").unlink()
    except OSError:
        pass


def write_windows_update_script(
    archive: Path, install_dir: Path, exe_name: str
) -> Path:
    """Extract the new version next to the install and write the swap helper.

    The helper waits for this process to exit, replaces the program folder
    and starts the new version.
    """
    install_dir = Path(install_dir)
    staging = install_dir.with_name(install_dir.name + ".new")
    if staging.exists():
        shutil.rmtree(staging)
    with zipfile.ZipFile(archive) as archive_file:
        members = archive_file.infolist()
        total = sum(member.file_size for member in members)
        if total > MAX_UPDATE_SIZE:
            raise UpdateError("The update archive is too large.")
        for member in members:
            name = Path(member.filename)
            if name.is_absolute() or ".." in name.parts:
                raise UpdateError("The update archive contains an unsafe path.")
        archive_file.extractall(staging)

    entries = list(staging.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        # Archives usually wrap everything in one folder - flatten it so the
        # helper can move the staging directory as a whole.
        inner = entries[0]
        for item in list(inner.iterdir()):
            shutil.move(str(item), str(staging / item.name))
        inner.rmdir()

    script = install_dir.with_name("update_steam_game_farmer.cmd")
    script.write_text(
        "@echo off\n"
        "timeout /t 2 /nobreak >NUL\n"
        ":wait\n"
        f'rmdir /s /q "{install_dir}" 2>NUL\n'
        f'if exist "{install_dir}" (\n'
        "  timeout /t 1 /nobreak >NUL\n"
        "  goto wait\n"
        ")\n"
        f'move "{staging}" "{install_dir}" >NUL\n'
        f'start "" "{install_dir / exe_name}"\n'
        # remove this helper script (the trick works while it is running)
        "(goto) 2>nul & del \"%~f0\"\n",
        encoding="utf-8",
    )
    # The archive has been extracted into the staging directory already.
    Path(archive).unlink(missing_ok=True)
    return script


def launch_windows_helper(script: Path) -> None:
    """Run the swap helper detached from this process."""
    subprocess.Popen(
        ["cmd", "/c", str(script)],
        creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        close_fds=True,
    )


def install_hint(kind: str) -> str:
    """A short, translated note on how to update this install type."""
    from .i18n import _

    return {
        "appimage": _("Replace the AppImage with the downloaded file."),
        "windows": _("Replace the program folder with the downloaded version."),
        "package": _("It was installed by a package manager - update it there."),
        "source": _("Update it with pip or git pull."),
    }.get(kind, "")


def check_for_update(
    manifest_url: str, current_version: str = __version__, key: str = ""
) -> UpdateInfo | None:
    """Return the newer version, or None when up to date.
    
    ``manifest_url`` may list several comma-separated addresses (mirrors).
    All of them are tried; the highest version wins. Thanks to the signature
    check any source is safe."""
    urls = [url.strip() for url in (manifest_url or "").split(",") if url.strip()]
    if not urls:
        return None

    errors = []
    best: UpdateInfo | None = None
    for url in urls:
        try:
            info = fetch_manifest(url, key)
        except UpdateError as exc:
            errors.append(f"{url}: {exc}")
            continue
        if best is None or is_newer(info.version, best.version):
            best = info

    if best is None:
        if errors:
            raise UpdateError("; ".join(errors))
        return None
    return best if is_newer(best.version, current_version) else None


def update_due(last_check: float, interval_seconds: int, now: float | None = None) -> bool:
    if interval_seconds <= 0:
        return True
    now = time.time() if now is None else now
    return now - last_check >= interval_seconds


def download_update(
    info: UpdateInfo,
    destination_dir: Path,
    session: requests.Session | None = None,
    kind: str | None = None,
) -> Path:
    """Download the artifact for this install with a verified sha256."""
    artifact = info.for_install(kind or install_type())
    if artifact is None:
        raise UpdateError("The update manifest has no artifact for this install.")

    session = session or requests.Session()
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)

    name = urlparse(artifact.url).path.rsplit("/", 1)[-1] or f"steam-game-farmer-{info.version}"
    name = name.replace("/", "_").replace("\\", "_") or "update"
    target = destination_dir / name

    digest = hashlib.sha256()
    try:
        with session.get(artifact.url, stream=True, timeout=60) as response:
            response.raise_for_status()
            with target.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=65536):
                    handle.write(chunk)
                    digest.update(chunk)
    except requests.RequestException as exc:
        target.unlink(missing_ok=True)
        raise UpdateError(f"The update could not be downloaded: {exc}") from exc

    if digest.hexdigest() != artifact.sha256:
        target.unlink(missing_ok=True)
        raise UpdateError("The downloaded update does not match its checksum.")
    return target

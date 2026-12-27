# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Translation support and a tiny gettext catalog toolchain.

All user-facing strings are wrapped in ``_()``. Translations live in
``steam_game_farmer/locale/<lang>/LC_MESSAGES/steam_game_farmer.po`` and are compiled to
``.mo`` files (no external gettext tools are required):

    python -m steam_game_farmer.i18n extract   # refresh steam_game_farmer.pot
    python -m steam_game_farmer.i18n compile   # compile every .po into .mo

Set the language with ``--lang`` (GUI), ``SGF_LANG`` or your normal
locale environment variables.
"""

from __future__ import annotations

import argparse
import ast
import gettext
import io
import json
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

DOMAIN = "steam_game_farmer"
LOCALE_DIR = Path(__file__).resolve().parent / "locale"

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")

LANGUAGE_NAMES = {
    "en": "English",
    "hu": "Magyar",
    "de": "Deutsch",
    "es": "Español",
    "fr": "Français",
    "it": "Italiano",
    "pl": "Polski",
    "pt": "Português",
    "ru": "Русский",
    "tr": "Türkçe",
    "zh": "中文",
}

_translation: gettext.NullTranslations | None = None
_language = "en"


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def language_file():
    """Where the GUI stores the chosen language."""
    from .config import config_dir

    return config_dir() / "language"


def read_saved_language() -> str:
    try:
        return normalize_language(language_file().read_text(encoding="utf-8"))
    except OSError:
        return ""


def save_language(language: str) -> None:
    path = language_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(language, encoding="utf-8")


_LANGUAGE_CODE = re.compile(r"[a-z0-9-]+")


def normalize_language(value: str | None) -> str:
    if not value:
        return ""
    value = value.split(":")[0]  # LANGUAGE can be a colon separated list
    value = value.split(".")[0].split("@")[0]
    value = value.split("_")[0].strip().lower()
    # Language codes become file names - allow nothing else.
    return value if _LANGUAGE_CODE.fullmatch(value) else ""


def detect_language(explicit: str | None = None) -> str:
    if explicit:
        return normalize_language(explicit) or "en"
    env_language = normalize_language(os.environ.get("SGF_LANG"))
    if env_language:
        return env_language
    saved = read_saved_language()
    if saved:
        return saved
    for variable in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        language = normalize_language(os.environ.get(variable))
        if language:
            return language
    return "en"


def setup(language: str | None = None) -> str:
    """Load the catalog for ``language`` (or the environment's language)."""
    global _translation, _language
    _language = detect_language(language)
    _translation = _load_catalog(_language)
    return _language


def _load_catalog(language: str) -> gettext.NullTranslations:
    """Load a catalog.
    
    User translations in the config directory take priority over the bundled
    ones. A newer .po file is compiled in memory, so editing a translation and
    restarting is enough."""
    candidates = [
        (user_translation_file(language, "po"), user_translation_file(language, "mo")),
        (locale_file(language, "po"), locale_file(language, "mo")),
    ]

    for po_file, mo_file in candidates:
        if po_file.exists() and (
            not mo_file.exists()
            or po_file.stat().st_mtime > mo_file.stat().st_mtime
        ):
            try:
                return gettext.GNUTranslations(
                    io.BytesIO(compile_po(po_file.read_text(encoding="utf-8")))
                )
            except OSError:
                pass
        if mo_file.exists():
            try:
                with mo_file.open("rb") as handle:
                    return gettext.GNUTranslations(handle)
            except (OSError, ValueError):
                pass

    return gettext.NullTranslations()


def current_language() -> str:
    return _language


def _(message: str) -> str:
    """Translate a message using the active catalog."""
    if _translation is None:
        setup()
    return _translation.gettext(message)


def available_languages() -> list[str]:
    languages = {
        path.parent.parent.name for path in LOCALE_DIR.glob("*/LC_MESSAGES/*.mo")
    }
    for path in user_translations_dir().glob("*"):
        if path.suffix in (".po", ".mo"):
            language = normalize_language(path.stem)
            if language:
                languages.add(language)
    return sorted(languages)


def locale_file(language: str, extension: str) -> Path:
    return LOCALE_DIR / language / "LC_MESSAGES" / f"{DOMAIN}.{extension}"


def user_translations_dir() -> Path:
    from .config import config_dir

    return config_dir() / "translations"


def user_translation_file(language: str, extension: str) -> Path:
    return user_translations_dir() / f"{normalize_language(language)}.{extension}"


def language_from_header(header: str) -> str:
    return normalize_language(header_value_from_text(header, "Language"))


def header_value_from_text(header: str, field: str) -> str:
    prefix = field.lower() + ":"
    for line in (header or "").splitlines():
        if line.lower().startswith(prefix):
            return line.split(":", 1)[1].strip()
    return ""


def catalog_header(language: str) -> str:
    """The header of the catalog used for ``language`` (user file first)."""
    for po_file in (
        user_translation_file(language, "po"),
        locale_file(language, "po"),
    ):
        try:
            entries = parse_po(po_file.read_text(encoding="utf-8"))
        except OSError:
            continue
        return entries.get("", "")

    # A downloaded file may only contain the compiled catalog.
    for mo_file in (
        user_translation_file(language, "mo"),
        locale_file(language, "mo"),
    ):
        try:
            with mo_file.open("rb") as handle:
                info = getattr(gettext.GNUTranslations(handle), "_info", {})
        except (OSError, ValueError):
            continue
        return "".join(f"{key}: {value}\n" for key, value in info.items())
    return ""


def translator_credit(language: str) -> str:
    """The translator named in the catalog header (Last-Translator)."""
    return header_value_from_text(catalog_header(language), "Last-Translator")


@dataclass
class TranslationEntry:
    """A downloadable translation from the online list."""

    language: str
    name: str
    url: str
    version: int = 0
    author: str = ""


def parse_translation_index(
    payload: dict, base_url: str = ""
) -> list[TranslationEntry]:
    """Parse the index.json file; invalid entries are skipped."""
    entries: list[TranslationEntry] = []
    items = (payload or {}).get("translations") if isinstance(payload, dict) else None
    for item in items or []:
        if not isinstance(item, dict):
            continue
        language = normalize_language(str(item.get("language") or ""))
        url = str(item.get("url") or item.get("file") or "")
        if not language or not url:
            continue
        if base_url and not urlparse(url).scheme:
            url = urljoin(base_url, url)
        parsed = urlparse(url)
        local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            continue
        try:
            version = int(item.get("version") or 0)
        except (TypeError, ValueError):
            version = 0
        entries.append(
            TranslationEntry(
                language=language,
                name=str(item.get("name") or language_name(language)),
                url=url,
                version=version,
                author=str(item.get("author") or ""),
            )
        )
    return entries


def fetch_translation_index(
    index_url: str, session: requests.Session | None = None
) -> list[TranslationEntry]:
    """Download the list of available translations."""
    session = session or requests.Session()
    response = session.get(index_url, timeout=20)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return parse_translation_index(payload, base_url=index_url)


def install_translation_data(
    language: str, content: bytes, extension: str = "po"
) -> Path:
    """Save translation content into the user directory."""
    language = normalize_language(language)
    if not language:
        raise ValueError("Invalid language code")
    if extension not in ("po", "mo"):
        raise ValueError("Only .po or .mo translation files are supported")
    if extension == "po":
        entries = parse_po(content.decode("utf-8"))
        if not any(msgid for msgid in entries):
            raise ValueError("The file contains no translations")

    target = user_translation_file(language, extension)
    target.parent.mkdir(parents=True, exist_ok=True)
    other = user_translation_file(language, "mo" if extension == "po" else "po")
    if other != target:
        other.unlink(missing_ok=True)
    target.write_bytes(content)
    return target


def download_translation(
    entry: TranslationEntry, session: requests.Session | None = None
) -> Path:
    """Download and install one translation."""
    session = session or requests.Session()
    response = session.get(entry.url, timeout=30)
    response.raise_for_status()
    return install_translation_data(entry.language, response.content, "po")


def install_translation(source: Path) -> str:
    """Copy a .po/.mo file into the user translation directory.
    
    Returns the language code it was installed as."""
    source = Path(source)
    content = source.read_bytes()

    if source.suffix == ".po":
        entries = parse_po(content.decode("utf-8"))
        language = language_from_header(entries.get("", "")) or normalize_language(
            source.stem
        )
        target = user_translation_file(language, "po")
    elif source.suffix == ".mo":
        language = normalize_language(source.stem)
        target = user_translation_file(language, "mo")
    else:
        raise ValueError("Only .po or .mo translation files are supported")

    if not language:
        raise ValueError("Could not determine the language of the file")

    target.parent.mkdir(parents=True, exist_ok=True)
    # Drop the other format so the newly installed file is the one used.
    other = user_translation_file(
        language, "mo" if target.suffix == ".po" else "po"
    )
    if other != target:
        other.unlink(missing_ok=True)
    target.write_bytes(content)
    return language


# -- catalog toolchain ---------------------------------------------------


def _unquote(value: str) -> str:
    try:
        return ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return value.strip('"')


def parse_po(text: str) -> dict[str, str]:
    """Parse a .po file into ``{msgid: msgstr}`` (plurals are not used)."""
    entries: dict[str, str] = {}
    msgid: str | None = None
    msgstr: str | None = None
    target = ""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("msgid "):
            if msgid is not None and msgstr is not None:
                entries[msgid] = msgstr
            msgid = _unquote(line[len("msgid ") :])
            msgstr = None
            target = "id"
        elif line.startswith("msgstr "):
            msgstr = _unquote(line[len("msgstr ") :])
            target = "str"
        elif line.startswith('"'):
            chunk = _unquote(line)
            if target == "id" and msgid is not None:
                msgid += chunk
            elif target == "str" and msgstr is not None:
                msgstr += chunk

    if msgid is not None and msgstr is not None:
        entries[msgid] = msgstr
    return entries


def compile_po(text: str) -> bytes:
    """Compile .po source into the binary .mo format."""
    # Like msgfmt: untranslated entries are left out so gettext falls back
    # to the original text instead of showing an empty string.
    entries = {
        msgid: msgstr
        for msgid, msgstr in parse_po(text).items()
        if not msgid or msgstr
    }
    keys = sorted(entries)
    count = len(keys)

    key_table_offset = 28
    value_table_offset = key_table_offset + count * 8
    keys_start = value_table_offset + count * 8

    key_data = b""
    key_table = b""
    for key in keys:
        encoded = key.encode("utf-8")
        key_table += struct.pack("<2I", len(encoded), keys_start + len(key_data))
        key_data += encoded + b"\0"

    values_start = keys_start + len(key_data)
    value_data = b""
    value_table = b""
    for key in keys:
        encoded = entries[key].encode("utf-8")
        value_table += struct.pack(
            "<2I", len(encoded), values_start + len(value_data)
        )
        value_data += encoded + b"\0"

    header = struct.pack(
        "<7I",
        0x950412DE,  # magic
        0,  # version
        count,
        key_table_offset,
        value_table_offset,
        0,  # hash table size
        0,  # hash table offset
    )
    return header + key_table + value_table + key_data + value_data


def extract_strings(paths) -> set[str]:
    """Find all literal ``_("...")`` messages in the given Python files."""
    strings: set[str] = set()
    for path in paths:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_"
                and node.args
            ):
                argument = node.args[0]
                if isinstance(argument, ast.Constant) and isinstance(
                    argument.value, str
                ):
                    strings.add(argument.value)
    return strings


def write_pot(strings: set[str], path: Path) -> None:
    lines = [
        "# Translation template for Steam Game Farmer.",
        "# Use: python -m steam_game_farmer.i18n extract",
        "msgid \"\"",
        "msgstr \"\"",
        '"Content-Type: text/plain; charset=UTF-8\\n"',
    ]
    for message in sorted(strings):
        lines.append("")
        lines.append(f"msgid {json.dumps(message, ensure_ascii=False)}")
        lines.append('msgstr ""')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compile_all(locale_dir: Path = LOCALE_DIR) -> list[Path]:
    written = []
    for po_path in sorted(locale_dir.glob("*/LC_MESSAGES/*.po")):
        mo_path = po_path.with_suffix(".mo")
        mo_path.write_bytes(compile_po(po_path.read_text(encoding="utf-8")))
        written.append(mo_path)
    return written


def dump_po(entries: dict[str, str]) -> str:
    """Serialise ``{msgid: msgstr}`` back into .po text."""
    lines = ['msgid ""', 'msgstr ""']
    for header_line in entries.get("", "").splitlines(keepends=True):
        lines.append(json.dumps(header_line, ensure_ascii=False))

    for msgid, msgstr in entries.items():
        if not msgid:
            continue
        lines.append("")
        lines.append(f"msgid {json.dumps(msgid, ensure_ascii=False)}")
        lines.append(f"msgstr {json.dumps(msgstr, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def sync_po(po_text: str, pot_text: str) -> tuple[str, int, int]:
    """Merge a template into a catalog while keeping existing translations.
    
    Returns ``(new_po_text, added, obsolete)``. Obsolete entries are kept so
    no translation work is lost."""
    existing = parse_po(po_text)
    template = parse_po(pot_text)

    entries: dict[str, str] = {}
    if "" in existing:
        entries[""] = existing[""]

    added = 0
    for msgid in template:
        if not msgid:
            continue
        if msgid in existing:
            entries[msgid] = existing[msgid]
        else:
            entries[msgid] = ""
            added += 1

    obsolete = 0
    for msgid, msgstr in existing.items():
        if msgid and msgid not in template:
            entries[msgid] = msgstr
            obsolete += 1

    return dump_po(entries), added, obsolete


def create_po(language: str, pot_path: Path | None = None) -> Path:
    """Create an empty catalog for ``language`` from the template."""
    pot_path = pot_path or LOCALE_DIR / f"{DOMAIN}.pot"
    if not pot_path.exists():
        raise FileNotFoundError(f"{pot_path} does not exist - run 'extract' first")

    template = parse_po(pot_path.read_text(encoding="utf-8"))
    header = (
        "Project-Id-Version: steam-game-farmer\n"
        f"Language: {language}\n"
        "MIME-Version: 1.0\n"
        "Content-Type: text/plain; charset=UTF-8\n"
        "Content-Transfer-Encoding: 8bit\n"
        f"Last-Translator: \n"
        f"Language-Team: {language}\n"
    )
    entries = {"": header}
    for msgid in template:
        if msgid:
            entries[msgid] = ""

    path = locale_file(language, "po")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_po(entries), encoding="utf-8")
    return path


def catalog_status(pot_path: Path | None = None) -> list[tuple[str, int, int]]:
    """Return ``(language, translated, total)`` for every catalog."""
    pot_path = pot_path or LOCALE_DIR / f"{DOMAIN}.pot"
    template = (
        {msgid for msgid in parse_po(pot_path.read_text(encoding="utf-8")) if msgid}
        if pot_path.exists()
        else set()
    )

    rows = []
    for po_path in sorted(LOCALE_DIR.glob("*/LC_MESSAGES/*.po")):
        language = po_path.parent.parent.name
        entries = parse_po(po_path.read_text(encoding="utf-8"))
        if template:
            translated = sum(1 for msgid in template if entries.get(msgid))
            total = len(template)
        else:
            translated = sum(1 for msgid, text in entries.items() if msgid and text)
            total = sum(1 for msgid in entries if msgid)
        rows.append((language, translated, total))
    return rows


def validate_catalog(entries: dict[str, str]) -> list[str]:
    """Report translations whose ``{placeholders}`` do not match the source."""
    problems = []
    for msgid, msgstr in entries.items():
        if not msgid or not msgstr:
            continue
        source = set(_PLACEHOLDER_RE.findall(msgid))
        translated = set(_PLACEHOLDER_RE.findall(msgstr))
        if source - translated:
            problems.append(
                f"{msgid!r}: missing {sorted(source - translated)} in translation"
            )
        if translated - source:
            problems.append(
                f"{msgid!r}: unknown {sorted(translated - source)} in translation"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m steam_game_farmer.i18n",
        description="Extract, edit and compile Steam Game Farmer translations.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract = subparsers.add_parser("extract", help="refresh the .pot template")
    extract.add_argument(
        "--output", type=Path, default=LOCALE_DIR / f"{DOMAIN}.pot"
    )
    subparsers.add_parser(
        "sync", help="merge the template into every .po file, keeping translations"
    )
    subparsers.add_parser("compile", help="compile every .po file into .mo")
    subparsers.add_parser("status", help="show translation progress")
    add = subparsers.add_parser("add", help="create a new language catalog")
    add.add_argument("language", help="language code, e.g. de or hu")
    subparsers.add_parser(
        "update", help="extract + sync + compile in one go"
    )
    manual = subparsers.add_parser(
        "manual", help="write the manual for one language from the catalog"
    )
    manual.add_argument("--language", required=True, help="language code, e.g. hu")
    manual.add_argument(
        "--output", type=Path, help="target file (default: print to stdout)"
    )

    args = parser.parse_args(argv)
    pot_path = LOCALE_DIR / f"{DOMAIN}.pot"

    def do_extract(output: Path) -> None:
        sources = sorted(Path(__file__).resolve().parent.glob("*.py"))
        strings = extract_strings(sources)
        # The manual is translated through the same catalog.
        from .manual import translatable_blocks

        strings |= set(translatable_blocks())
        write_pot(strings, output)
        print(f"wrote {len(strings)} message(s) to {output}")

    def do_sync() -> int:
        if not pot_path.exists():
            print(f"{pot_path} does not exist - run 'extract' first")
            return 2
        pot_text = pot_path.read_text(encoding="utf-8")
        for po_path in sorted(LOCALE_DIR.glob("*/LC_MESSAGES/*.po")):
            text, added, obsolete = sync_po(
                po_path.read_text(encoding="utf-8"), pot_text
            )
            po_path.write_text(text, encoding="utf-8")
            language = po_path.parent.parent.name
            print(f"{language}: {added} new, {obsolete} obsolete")
        return 0

    def do_compile() -> None:
        for path in compile_all():
            print(f"compiled {path}")

    if args.command == "extract":
        do_extract(args.output)
    elif args.command == "sync":
        return do_sync()
    elif args.command == "compile":
        do_compile()
    elif args.command == "status":
        for language, translated, total in catalog_status():
            print(f"{language}: {translated}/{total} translated")
    elif args.command == "add":
        path = create_po(args.language)
        print(f"created {path}")
        print("Translate the msgstr values, then run: python -m steam_game_farmer.i18n compile")
    elif args.command == "manual":
        from .manual import render_manual

        content = render_manual(args.language)
        if args.output:
            args.output.write_text(content, encoding="utf-8")
            print(f"wrote {args.output}")
        else:
            print(content)
    elif args.command == "update":
        do_extract(pot_path)
        code = do_sync()
        if code:
            return code
        do_compile()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

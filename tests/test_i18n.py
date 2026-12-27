# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import gettext
from pathlib import Path

import pytest

from steam_game_farmer.i18n import (
    TranslationEntry,
    _,
    available_languages,
    catalog_status,
    compile_po,
    create_po,
    detect_language,
    download_translation,
    dump_po,
    extract_strings,
    fetch_translation_index,
    install_translation,
    install_translation_data,
    normalize_language,
    parse_po,
    parse_translation_index,
    save_language,
    setup,
    sync_po,
    user_translation_file,
    validate_catalog,
)

HU_PO = (
    Path(__file__).parents[1]
    / "steam_game_farmer"
    / "locale"
    / "hu"
    / "LC_MESSAGES"
    / "steam_game_farmer.po"
)

PO_SOURCE = """
msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: hu\\n"

msgid "Log in"
msgstr "Bejelentkezés"

msgid "Hello {name}"
msgstr "Szia {name}"
"""


def test_parse_po() -> None:
    entries = parse_po(PO_SOURCE)
    assert entries["Log in"] == "Bejelentkezés"
    assert entries["Hello {name}"] == "Szia {name}"


def test_compile_po_roundtrip(tmp_path) -> None:
    messages = tmp_path / "hu" / "LC_MESSAGES"
    messages.mkdir(parents=True)
    (messages / "steam_game_farmer.mo").write_bytes(compile_po(PO_SOURCE))

    translation = gettext.translation(
        "steam_game_farmer", localedir=str(tmp_path), languages=["hu"]
    )

    assert translation.gettext("Log in") == "Bejelentkezés"
    assert translation.gettext("Hello {name}").format(name="Ana") == "Szia Ana"
    assert translation.gettext("untranslated") == "untranslated"


def test_normalize_language() -> None:
    assert normalize_language("hu_HU.UTF-8") == "hu"
    assert normalize_language("en_US:hu") == "en"
    assert normalize_language(None) == ""


def test_detect_language(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SGF_LANG", raising=False)
    monkeypatch.setenv("LANG", "hu_HU.UTF-8")
    assert detect_language() == "hu"
    assert detect_language("en") == "en"


def test_saved_language_wins_over_locale(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SGF_LANG", raising=False)
    monkeypatch.setenv("LANG", "hu_HU.UTF-8")
    save_language("en")
    assert detect_language() == "en"


def test_sgf_lang_wins_over_saved_language(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SGF_LANG", "hu")
    save_language("en")
    assert detect_language() == "hu"


def test_extract_strings(tmp_path) -> None:
    source = tmp_path / "sample.py"
    source.write_text(
        'a = _("One")\n'
        'b = _("Two")\n'
        'c = _("One")\n'
        'd = "Ignored"\n'
        'e = _(f"Not literal")\n',
        encoding="utf-8",
    )

    assert extract_strings([source]) == {"One", "Two"}


def test_dump_po_roundtrip() -> None:
    entries = {
        "": "Language: hu\n",
        "Log in": "Bejelentkezés",
        "Hello {name}": "Szia {name}",
    }
    assert parse_po(dump_po(entries)) == entries


def test_sync_po_adds_missing_and_keeps_obsolete() -> None:
    po = (
        'msgid ""\nmsgstr "Language: hu\\n"\n\n'
        'msgid "Old"\nmsgstr "Régi"\n\n'
        'msgid "Known"\nmsgstr "Ismert"\n'
    )
    pot = (
        'msgid ""\nmsgstr ""\n\n'
        'msgid "Known"\nmsgstr ""\n\n'
        'msgid "New"\nmsgstr ""\n'
    )

    text, added, obsolete = sync_po(po, pot)

    entries = parse_po(text)
    assert entries["Known"] == "Ismert"
    assert entries["New"] == ""
    assert entries["Old"] == "Régi"
    assert (added, obsolete) == (1, 1)


def test_validate_catalog_placeholder_mismatch() -> None:
    assert validate_catalog({"Hi {name}": "Szia {name}"}) == []

    missing = validate_catalog({"Hi {name}": "Szia"})
    assert len(missing) == 1 and "missing" in missing[0]

    unknown = validate_catalog({"Hi": "Szia {name}"})
    assert len(unknown) == 1 and "unknown" in unknown[0]


def test_install_translation_po(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "hungarian.po"
    source.write_text(PO_SOURCE, encoding="utf-8")

    language = install_translation(source)

    assert language == "hu"
    target = user_translation_file("hu", "po")
    assert target.exists()
    assert target.read_text(encoding="utf-8") == PO_SOURCE


def test_install_translation_mo(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "de.mo"
    source.write_bytes(compile_po(PO_SOURCE))

    language = install_translation(source)

    assert language == "de"
    assert user_translation_file("de", "mo").exists()


def test_install_translation_rejects_other_files(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "notes.txt"
    source.write_text("hi")

    with pytest.raises(ValueError):
        install_translation(source)


def test_user_translation_overrides_bundled(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target = user_translation_file("zz", "po")
    target.parent.mkdir(parents=True)
    target.write_text(
        'msgid ""\nmsgstr "Language: zz\\n"\n\nmsgid "Stop"\nmsgstr "USER OVERRIDE"\n',
        encoding="utf-8",
    )

    setup("zz")

    assert _("Stop") == "USER OVERRIDE"
    assert _("untranslated") == "untranslated"


def test_available_languages_includes_user_files(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target = user_translation_file("zz", "po")
    target.parent.mkdir(parents=True)
    target.write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")

    languages = available_languages()

    assert "zz" in languages
    assert "hu" in languages


def test_parse_translation_index() -> None:
    payload = {
        "translations": [
            {"language": "hu", "name": "Magyar", "file": "hu.po", "version": 2},
            {"language": "de", "url": "https://example.com/de.po"},
            {"language": "fr", "url": "http://insecure.example.com/fr.po"},
            {"language": "../evil", "url": "https://example.com/evil.po"},
            {"language": "it"},
            "not a dict",
        ]
    }

    entries = parse_translation_index(
        payload, base_url="https://example.com/translations/index.json"
    )

    assert entries == [
        TranslationEntry("hu", "Magyar", "https://example.com/translations/hu.po", 2),
        TranslationEntry("de", "Deutsch", "https://example.com/de.po", 0),
    ]


def test_parse_translation_index_accepts_local_test_servers() -> None:
    payload = {"translations": [{"language": "xx", "url": "http://127.0.0.1:8000/xx.po"}]}
    assert len(parse_translation_index(payload)) == 1


def test_fetch_translation_index(monkeypatch) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

        def json(self):
            return {"translations": [{"language": "hu", "file": "hu.po"}]}

    class FakeSession:
        def get(self, url, timeout=None):
            self.requested = url
            return FakeResponse()

    session = FakeSession()
    entries = fetch_translation_index(
        "https://example.com/translations/index.json", session=session
    )

    assert session.requested == "https://example.com/translations/index.json"
    assert entries[0].url == "https://example.com/translations/hu.po"


def test_install_translation_data_rejects_empty_catalog(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(ValueError):
        install_translation_data("de", b"msgid \"\"\nmsgstr \"\"\n")


def test_download_translation(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    class FakeResponse:
        content = PO_SOURCE.encode()

        def raise_for_status(self) -> None:
            pass

    class FakeSession:
        def get(self, url, timeout=None):
            return FakeResponse()

    entry = TranslationEntry("hu", "Magyar", "https://example.com/hu.po")
    target = download_translation(entry, session=FakeSession())

    assert target.read_text(encoding="utf-8") == PO_SOURCE


def test_create_po_and_status(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("steam_game_farmer.i18n.LOCALE_DIR", tmp_path)
    pot_path = tmp_path / "steam_game_farmer.pot"
    pot_path.write_text(
        'msgid ""\nmsgstr ""\n\nmsgid "One"\nmsgstr ""\n\nmsgid "Two"\nmsgstr ""\n',
        encoding="utf-8",
    )

    path = create_po("de", pot_path=pot_path)

    entries = parse_po(path.read_text(encoding="utf-8"))
    assert "de" in entries[""]
    assert entries["One"] == ""
    assert entries["Two"] == ""
    assert catalog_status(pot_path=pot_path) == [("de", 0, 2)]


def test_hungarian_catalog_covers_every_string() -> None:
    package_dir = HU_PO.parents[3]
    strings = extract_strings(sorted(package_dir.glob("*.py")))
    entries = parse_po(HU_PO.read_text(encoding="utf-8"))

    missing = sorted(message for message in strings if message not in entries)
    assert missing == []


def test_hungarian_catalog_has_valid_placeholders() -> None:
    entries = parse_po(HU_PO.read_text(encoding="utf-8"))
    assert validate_catalog(entries) == []


def test_hungarian_mo_file_is_up_to_date() -> None:
    assert HU_PO.with_suffix(".mo").read_bytes() == compile_po(
        HU_PO.read_text(encoding="utf-8")
    )


def test_hungarian_translation_loads() -> None:
    translation = gettext.translation(
        "steam_game_farmer", localedir=str(HU_PO.parents[2]), languages=["hu"]
    )
    assert translation.gettext("Log in") == "Bejelentkezés"
    assert translation.gettext("Start idling") == "Farmolás indítása"


def test_normalize_language_rejects_paths() -> None:
    assert normalize_language("../evil") == ""
    assert normalize_language("a/b") == ""
    assert normalize_language("hu_HU.UTF-8") == "hu"


def test_parse_translation_index_reads_the_author() -> None:
    payload = {
        "translations": [
            {
                "language": "de",
                "url": "https://example.com/de.po",
                "author": "Jemand",
            }
        ]
    }
    entries = parse_translation_index(payload)
    assert entries[0].author == "Jemand"


def test_translator_credit_from_catalog_header(monkeypatch, tmp_path) -> None:
    from steam_game_farmer.i18n import translator_credit

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target = user_translation_file("zz", "po")
    target.parent.mkdir(parents=True)
    target.write_text(
        'msgid ""\nmsgstr ""\n'
        '"Language: zz\\n"\n'
        '"Last-Translator: Someone <someone@example.com>\\n"\n\n'
        'msgid "Stop"\nmsgstr "STOP"疗程\n'.replace("疗程", ""),
        encoding="utf-8",
    )

    assert translator_credit("zz") == "Someone <someone@example.com>"
    assert translator_credit("yy") == ""


def test_untranslated_entries_fall_back_to_english() -> None:
    import gettext as gettext_module

    source = 'msgid ""\nmsgstr ""\n\nmsgid "Log in"\nmsgstr "Anmelden"\n\nmsgid "Stop"\nmsgstr ""\n'
    catalog = gettext_module.GNUTranslations(
        __import__("io").BytesIO(compile_po(source))
    )
    assert catalog.gettext("Log in") == "Anmelden"
    assert catalog.gettext("Stop") == "Stop"

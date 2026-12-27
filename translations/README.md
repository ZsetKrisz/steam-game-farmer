# Online translations

Extra UI translations that users can download from inside the app
(Settings -> Language -> More...). The bundled languages (English, Hungarian)
do not belong here - only additional languages.

## Adding a translation

1. Copy the template:

   ```sh
   cp steam_game_farmer/locale/steam_game_farmer.pot translations/<lang>.po
   ```

2. Translate the `msgstr` values and fill in the header, especially
   `Last-Translator` - the app shows that name in the About window:

   ```
   "Language: de\n"
   "Last-Translator: Somebody <somebody@example.com>\n"
   ```

3. Check it and regenerate the index (the `author` field comes from
   `Last-Translator`, the language from the header):

   ```sh
   python -m steam_game_farmer.i18n status
   python -m steam_game_farmer.release index \
       --dir translations \
       --base-url https://raw.githubusercontent.com/ZsetKrisz/steam-game-farmer/main/translations
   ```

4. Commit both `<lang>.po` and `index.json`.

Users point the app at `index.json` with `translation_url` in their
`config.toml`, and it offers the listed languages for download.

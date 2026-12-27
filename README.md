<h1 align="center">Steam Game Farmer</h1>

<p align="center"><img src="docs/icon.png" alt="Steam Game Farmer icon" width="96"></p>

Steam Game Farmer farms Steam trading card drops on Linux and Windows (and
any OS with Python): it finds the Steam games that still have trading card
drops and keeps them "running" until the drops are collected.

It is pure Python and talks to Steam directly with
[ValvePython/steam](https://github.com/ValvePython/steam) - the Steam client
does **not** have to be running and no native `steam_api` library is needed.
It uses Steam's WebSocket CM transport, since the legacy TCP CMs are rejected
by current Steam servers.

## Features

- Reads your card drops remaining from the Steam Community badge pages
- Idles games one by one, in parallel, or in "fast mode"
- Two inventory views: a detailed list (only games with drops left, with a
  search filter) and a capsule grid with cover art (green border = currently
  farming, yellow = cards left but waiting, right-click for a menu); in
  single mode you can click a capsule to switch to that game
- Profile header after login: avatar, alias, drops left and games to idle,
  the game currently being farmed, with logout and a settings menu (including
  an About dialog)
- Farmer page ("Game time boost"): pick any owned game (by name search or
  app id) and idle it indefinitely or for a set number of minutes, without
  badge checks (up to 10 games at once, shown as capsules)
- Blacklist page: blacklisted games are never farmed; remove them by clicking
  their capsule, add them from the list view
- Pauses automatically while your Steam client is playing a game, and resumes
  20 seconds after it stops
- Automatically stops idling a game when its drops are gone
- Blacklist, whitelist, sort order, playtime filter and max-games limit
- Doesn't spam your friends with "Now playing" notifications
- Tray icon, desktop notifications, session statistics and remembered UI
  state
- Steam Guard (email / mobile) prompt, sentry file and password-less logins
  with a saved Steam session token, or login with browser cookies
- TOML config file plus command line overrides
- Three frontends: GTK4 (Linux), Qt (Windows and Linux) and a CLI
- English and Hungarian UI out of the box, more languages downloadable from
  the online index; switchable from the settings menu (gettext)
- Signed update checking with self-install for the AppImage and the Windows
  build
- Re-checks more often when only one drop is left
- Cleanly clears "games played" on Ctrl+C

## Requirements

- Python 3.11+
- A Steam account that owns games with trading card drops
- Network access to Steam

## Install

```sh
git clone https://github.com/ZsetKrisz/steam-game-farmer.git
cd steam-game-farmer
python3 -m venv .venv
. .venv/bin/activate
pip install .
```

For development (runs the tests):

```sh
pip install -e ".[dev]"
pytest
```

## Usage

### Command line

```sh
steam-game-farmer --username your_steam_account
```

You will be asked for your password and, if needed, a Steam Guard code.
Login uses Steam's modern client authentication; the resulting session token
is stored in `~/.config/steam-game-farmer/refresh_token` (`chmod 600`) so
later runs do not need the password. A sentry file is kept there as well.
Nothing else is stored - the password is never written to disk.

Useful options:

```sh
steam-game-farmer --dry-run                 # log in, list what would be idled, exit
steam-game-farmer --mode single             # one game at a time
steam-game-farmer --mode multi              # all games at once (default)
steam-game-farmer --mode fast               # simultaneous + solo bursts
steam-game-farmer --max-games 10
steam-game-farmer --blacklist 730,440
steam-game-farmer --whitelist 400,620        # only idle these app ids
steam-game-farmer --sort mostcards
steam-game-farmer --check-interval 10m
steam-game-farmer --no-invisible            # keep your normal chat status
steam-game-farmer --farm 440,570             # game time boost, no badge checks
steam-game-farmer --farm 440 --minutes 30   # ... for 30 minutes
steam-game-farmer --stats                  # show past sessions
steam-game-farmer --check-updates          # compare with update_url
steam-game-farmer --manual                 # print the manual
steam-game-farmer --no-save-login          # do not store the session token
steam-game-farmer --example-config          # print a sample config.toml
steam-game-farmer --help
```

The password can also be supplied without a prompt:

```sh
echo "$STEAM_PASSWORD" | steam-game-farmer --username me --password-stdin
# or
STEAM_PASSWORD=... steam-game-farmer --username me
```

### Logging in with browser cookies

Instead of a password you can reuse the cookies of a browser session that is
already logged in to `steamcommunity.com`. In the browser's developer tools go
to Application/Storage -> Cookies -> `https://steamcommunity.com` and copy
`steamLoginSecure` and `sessionid`:

```sh
printf '%s\n' 'sessionid=...; steamLoginSecure=...' | steam-game-farmer --cookies-stdin
```

The cookies are exchanged for a short-lived Steam web logon token
(`steamcommunity.com/chat/clientjstoken`) and are never written to disk. Treat
them like your password: `--cookies` puts them into your shell history and
process list, `--cookies-stdin` does not. The GUI's "Browser cookies" tab asks
for the two cookies in separate fields.

### Desktop GUI (GTK4)

A GTK4 frontend is included:

```sh
steam-game-farmer-gui
```

It has the login form (with Steam Guard entry), a checkable game list, mode
selection, start/stop buttons and a live log:

![GTK4 GUI](docs/gui.png)

The capsule view shows only games with drops left - a green border means the
game is being farmed right now, yellow means it still has cards but is waiting:

![Capsules](docs/capsules.png)

The farmer tab lets you pick any owned game (by name search or app id) and
idle it indefinitely or for a set number of minutes:

![Farmer](docs/farmer.png)

The blacklist tab shows games that are never farmed - click a capsule to
remove it from the blacklist, or use the button in the list view to add one:

![Blacklist](docs/blacklist.png)

It needs GTK4 and PyGObject from your distribution, for example:

- Arch/CachyOS: `sudo pacman -S gtk4 python-gobject`
- Debian/Ubuntu: `sudo apt install python3-gi gir1.2-gtk-4.0`

### Qt GUI (Windows-friendly)

A second frontend built on Qt works on Windows and Linux (official PySide6
wheels, native tray icon and notifications):

```sh
pip install ".[qt]"
steam-game-farmer-qt
```

The GTK GUI is the full-featured Linux one; the Qt GUI covers the same core
workflow (login, list, capsules, game time boost, blacklist, options, tray).

### GTK GUI notes

Because PyGObject comes from the system, create the virtualenv with access to
system packages:

```sh
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
pip install .
steam-game-farmer-gui
```

## Configuration

`steam_game_farmer` reads `~/.config/steam-game-farmer/config.toml` (or
`$XDG_CONFIG_HOME/steam-game-farmer/config.toml`) if it exists. Command line
options override the file.

```toml
username = "your_steam_account"

mode = "multi"              # single | multi | fast
max_games = 30              # Steam allows at most 32 games at once
check_interval = "15m"      # how long to idle before re-checking drops
short_check_interval = "5m" # re-check interval when only one drop is left
fast_cycle = "5m"           # fast mode: simultaneous idling period
fast_solo = 5               # fast mode: seconds per solo game burst
resume_delay = "20s"        # wait after your Steam client stops playing

blacklist = [730, 440]       # never idle these app ids
whitelist = []              # if set, only idle these app ids
idle_only_played = false    # only idle games that have been played before
invisible = true            # appear offline in chat while idling
update_url = ""             # signed latest.json (comma-separated mirrors allowed)
translation_url = ""        # index.json listing downloadable translations
sort = "default"            # default | mostcards | leastcards
```

`blacklist` and `whitelist` cannot be used together. Durations accept plain
seconds (`900`) or strings (`30s`, `15m`, `1h30m`).

## Translations

The UI uses gettext. English is the source language and a Hungarian catalog
ships with the project. Choose a language with the settings menu (cogwheel) in
the GUI, `--lang hu` (GUI and CLI), `SGF_LANG=hu`, or your normal locale
environment variables. The GUI stores the chosen language in
`~/.config/steam-game-farmer/language`.

**Integrating your own translation**: put a `<language>.po` or `<language>.mo`
file into `~/.config/steam-game-farmer/translations/` - it is loaded
automatically on startup and overrides the bundled catalog for that language.
The GUI's Options window can also install a translation file (a file picker)
and export the current catalog as a `.po` for editing. Editing an installed
`.po` is enough: a newer `.po` is compiled in memory at startup.

**Downloading translations**: if `translation_url` in `config.toml` points to
an index file, the Options window's *Available translations* button lists the
offered languages and downloads them with one click. The index format is:

```json
{"translations": [
  {"language": "de", "name": "Deutsch", "author": "Someone", "url": "https://example.com/de.po", "version": 1}
]}
```

Relative `url`/`file` values are resolved against the index URL; entries must
be HTTPS (or a local test server) and valid language codes.

**Contributing a translation**: published translations live in the
[`translations/`](translations/) folder - copy
`steam_game_farmer/locale/steam_game_farmer.pot` to `<language>.po`, translate
the `msgstr` values and fill in your name in the header
(`Last-Translator: Your Name <you@example.com>` - it is shown in the About
window and in the download list). Send the finished file to
**zsetkrisz@gmail.com** and it will be added after review.

Some extra details:

- The **manual** is translated through the same catalog: its English text
  lives in `steam_game_farmer/data/MANUAL.md`, and the `manual` command above
  renders the translated document - so a translator covers the UI and the
  manual with one file.
- Untranslated entries simply fall back to English (they are left out of the
  compiled catalog), so a partial translation is fine.
- The translator named in `Last-Translator` is credited in the About window,
  per language.

All user-facing strings are wrapped in `_()`. The helper commands are:

```sh
python -m steam_game_farmer.i18n update    # extract + sync all .po files + compile
python -m steam_game_farmer.i18n status    # translation progress per language
python -m steam_game_farmer.i18n add de    # create a new language catalog
python -m steam_game_farmer.i18n manual --language hu   # render the manual
```

`sync` merges newly added strings into every catalog without touching existing
translations (obsolete entries are kept so nothing is lost). No external
gettext tools are needed - `steam_game_farmer/i18n.py` contains a small `.po` to `.mo`
compiler. The test suite checks that the Hungarian catalog covers every
extracted string, that its placeholders match the source strings, and that its
`.mo` file is up to date.

## Updates

The GUI can check for new releases when **Automatic updates** is enabled in
the Options (every start, daily or weekly). Set `update_url` in `config.toml` to
the published `latest.json`. Updates must be signed with the project's
release key:

```sh
python -m steam_game_farmer.release keygen      # once: creates update_key.pem
python -m steam_game_farmer.release manifest \
    --version 0.9.3 --file dist/Steam_Game_Farmer-0.9.3-x86_64.AppImage \
    --url https://github.com/ZsetKrisz/steam-game-farmer/releases/download/v0.9.3/Steam_Game_Farmer-0.9.3-x86_64.AppImage
```

Publish `latest.json` and `latest.json.sig` next to the release artifact.
Keep `update_key.pem` private and backed up - every released app trusts the
matching public key.

Install types are detected automatically: an **AppImage** replaces itself
(rename + restart), a **Windows** build swaps its program folder through a
small helper script, and **package-managed** or **source** installs are only
notified (update those with your package manager, `pip` or `git pull`).

## How it works

1. Log in to Steam's CM servers over a WebSocket CM connection.
2. Scrape `steamcommunity.com/my/badges` for every game with card drops left.
3. Tell Steam which games are "being played" (`ClientGamesPlayed`), up to 32
   at a time.
4. Periodically re-read the badge page of the idled game(s), stop idling those
   that reached zero drops, and continue with the rest.
5. On exit, clear the played games so your profile is not left "in-game".

## Troubleshooting

- **`ServiceUnavailable` on login** - current Steam CMs reject logons sent
  over the legacy TCP transport. This program uses WebSocket CMs
  automatically (`wsproto`); if the error persists, Steam may be having a bad
  time, so retry later.
- **`Steam login failed: ...`** - wrong password or an expired Steam Guard
  code. Delete `~/.config/steam-game-farmer/refresh_token` and retry.
- **Steam Guard every time** - make sure
  `~/.config/steam-game-farmer/` is writable; the sentry file lives there.
- **No games found** - the account has no card drops left, or the badge pages
  were blocked. Try `steam-game-farmer --dry-run`.
- **`ImportError` / protobuf errors** - the bundled Steam protobuf files need
  protobuf's pure-Python mode; the program sets
  `PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python` automatically. Make sure
  `protobuf`, `gevent`, `eventemitter` and `beautifulsoup4` are installed
  (`pip install .` does this).
- **Multiple Steam sessions** - running the Steam client at the same time is
  fine, but idling from two clients with the same account at once will
  confuse the "games played" state.

## Disclaimer

Automating card drops may violate the Steam Subscriber Agreement.
Valve is chill about it, but just to be safe: Use at your
own risk; I provide no warranty. This project is not affiliated with
Valve.

## Credits

- [Idle Master](https://github.com/jshackles/idle_master) by jshackles and
  the Idle Master Extended fork by Jonas Nilson (the behaviour and UI ideas
  this project is inspired by)
- [ValvePython/steam](https://github.com/ValvePython/steam) for the Steam
  protocol implementation
- Steam's badge page HTML structure for the card drop information

## License

Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

Steam Game Farmer is licensed under the GNU Affero General Public License,
version 3 or later (AGPL-3.0-or-later). See [LICENSE](LICENSE) and
[NOTICE](NOTICE).

You are free to use, study, share and modify it. If you distribute it, or run
a modified version as a network service, you must publish your source under
the same license and keep the copyright notices. The name
"Steam Game Farmer" and its icon identify this project - forks must use a
different name.

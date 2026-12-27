# Steam Game Farmer - Manual

Steam Game Farmer farms Steam trading card drops by reporting your games as
"being played" to Steam. It never launches or downloads games, and it only
needs your Steam account - no Steam client has to be running.

## The three frontends

- **GTK GUI** (`steam-game-farmer-gui`, Linux) - the full-featured desktop app.
- **Qt GUI** (`steam-game-farmer-qt`, Windows and Linux) - the same workflow
  with a native look on Windows.
- **CLI** (`steam-game-farmer`) - for terminals and scripts.

Everything below applies to both GUIs unless stated otherwise.

## Logging in

- **Password tab**: enter your Steam username and password. Steam Guard codes
  (email or mobile app) are asked when Steam requires them. The login uses
  Steam's own authentication flow, so your password is never sent to the
  game servers directly.
- **Browser cookies tab**: copy `steamLoginSecure` and `sessionid` from your
  browser (DevTools -> Application -> Cookies -> steamcommunity.com). Cookies
  are login credentials - treat them like a password.
- **Saved session**: only password logins are saved, in
  `~/.config/steam-game-farmer/refresh_token` (Windows:
  `%APPDATA%\steam-game-farmer\`). If a saved session exists the program logs
  in automatically at startup. Use "Delete saved login" in the Options to
  remove it.

While running, the idler appears offline ("invisible") in chat
(`invisible = false` in the config disables that).

## The main page

![The main window](main-window.png)

- **List**: every game with card drops left. Untick a game to skip it, use the
  filter entry to search, and the button at the bottom ticks or unticks
  everything visible. The button on each row adds the game to the blacklist.
- **Capsules**: the same games as cover art. Green border = being farmed now,
  yellow = cards left but waiting, red = blacklisted (shown, never farmed).
  In `single` mode, click a capsule to switch to that game; right-click for a
  menu (farm now, blacklist, open the badge page).

![The capsule view](capsules.png)

- **Game time boost**: pick any owned game (search by name or type an app id)
  and idle it without badge checks - indefinitely or for a set number of
  minutes. Up to 10 games at once; the chosen games appear as capsules above
  the list. The start button becomes the stop button while boosting.

![Game time boost](game-time-boost.png)

- **Blacklist**: games that are never farmed. Right-click a capsule to remove
  it. The blacklist is stored in `blacklist.txt` and shared by the CLI.

Start with **Start farming**. The mode selector (`multi`, `single`, `fast`)
is in the title bar. The countdown shows the next drop check; **Check now**
shortens it to one second.

The status light tells you what is happening:

- blue: ready / not started / finished
- green: idling
- yellow: reading badge pages
- red: disconnected, reconnect failed, or your Steam client is playing a game

## Modes

- `multi`: idle all selected games at once (Steam allows 32 at most).
- `single`: idle one game at a time.
- `fast`: idle all at once for a while, then give each game a short solo
  burst - that is when drops are handed out.

## Settings (cogwheel)

- **Language** - English / Magyar, or "More..." to download more. The GTK
  version switches immediately, the Qt version needs a restart.
- **Options**
  - Close to tray (keep running in the system tray when the window closes)
  - Save login session (password logins only)
  - Auto-start farming (starts right after your games load)
  - Default farming mode
  - Notifications (desktop notification when a session ends)
  - Automatic updates + check interval (every start / daily / weekly)
  - Check for updates now
  - Available translations / install / export translation files
  - Delete saved login, delete statistics, clear log
- **Manual**, **Statistics**, **About**

## Updates

Updates are checked against a signed manifest and are only accepted when the
signature matches the project's release key; the downloaded file is verified
against its checksum too. Install types are recognised:

- AppImage: the program can replace itself and restart.
- Windows build: a small helper swaps the program folder and restarts it.
- Package-managed or source installs: you are only notified - update with
  your package manager, `pip` or `git pull`.

## Good to know

- While your Steam client is playing a game, idling pauses; it resumes about
  20 seconds after the game is closed.
- Closing the window while "Close to tray" is on hides it; the tray icon's
  menu brings it back or quits.
- Checked games, mode and window size are remembered between runs.
- Card drops are limited per game; new cards may appear when you add games,
  refund one, or receive booster packs.
- Log file: `~/.config/steam-game-farmer/steam-game-farmer.log`.
- Configuration: `~/.config/steam-game-farmer/config.toml`
  (`steam-game-farmer --example-config` prints a sample).

## CLI quick reference

```sh
steam-game-farmer                     # farm all games with drops left
steam-game-farmer --mode single
steam-game-farmer --farm 440,570      # game time boost
steam-game-farmer --stats
steam-game-farmer --check-updates
steam-game-farmer --manual
```

## Troubleshooting

- **HTTP 429 from steamcommunity.com**: Steam rate limits the profile page;
  the program retries with backoff and falls back to saved profile data.
- **Disconnects while you play**: Steam does not allow two clients to play at
  once; the idler waits for your client to stop, then reconnects.
- **Steam Guard keeps asking**: make sure the config folder is writable.
- **Nothing to idle**: no card drops left on the account.

## Disclaimer

Automating card drops may violate the Steam Subscriber Agreement - use at
your own risk. Not affiliated with Valve.

Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com> - AGPL-3.0-or-later,
see LICENSE.

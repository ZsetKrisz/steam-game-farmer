# Steam Game Farmer - Manual

Steam Game Farmer farms Steam trading card drops by reporting your games as
"being played" to Steam. It does not launch or download games.

## Logging in

- **Password tab**: enter your Steam username and password. A Steam Guard code
  (email or mobile app) is asked when Steam requires it. After the first
  successful login the session token is saved, so later runs usually need no
  password. The token lives in `~/.config/steam-game-farmer/refresh_token`.
- **Browser cookies tab**: copy `steamLoginSecure` and `sessionid` from your
  browser (DevTools -> Application -> Cookies -> steamcommunity.com).
  Cookies are login credentials, so treat them like a password.

The idler appears offline ("invisible") in chat while it runs
(`invisible = false` in the config to disable that).

## The main page

- **List**: every game with card drops left. Untick a game to skip it, use
  the filter entry to search, and the button at the bottom ticks or unticks
  everything that is visible.
- **Capsules**: the same games as cover art. Green border = being farmed now,
  yellow = cards left but waiting, red = blacklisted (shown but never farmed).
  In `single` mode, click a capsule to switch to that game; right-click for a
  menu (idle now, add to blacklist, open badge page).
- **Game time boost**: pick any owned game (search by name or type an app id)
  and idle it indefinitely or for a set number of minutes. Up to 10 games at
  once; the chosen games appear as capsules above the list.
- **Blacklist**: games that are never farmed. Hover a capsule and click the X
  to remove it from the blacklist. In the list view, the button on each row
  adds a game to the blacklist.

Start idling with **Start idling**; the mode selector (`multi`, `single`,
`fast`) is in the title bar. The countdown shows the next drop check;
**Check now** shortens it to one second.

## Modes

- `multi`: idle all selected games at once (Steam allows 32 at most).
- `single`: idle one game at a time.
- `fast`: idle all at once for a while, then give each game a short solo
  burst, which is when drops are handed out.

## Settings (cogwheel)

- Language (English / Magyar)
- Options: close to tray, save login session, auto-start farming, default
  farming mode, delete saved login, clear the log
- Manual (this text), statistics of past sessions, About

## Updates

With **Automatic updates** enabled in the Options, the program can check for a new
version (every start, daily or weekly) at the `update_url` from
`config.toml`. Updates are only accepted when they are signed by the
project's release key, and the downloaded file is verified against the
checksum in the signed manifest. Nothing is installed automatically - the
downloaded file is saved under `~/.config/steam-game-farmer/updates/`.

## Good to know

- While your Steam client is playing a game, idling pauses. It resumes about
  20 seconds after the game is closed.
- Closing the window while idling keeps the program running in the system
  tray (left-click the tray icon to get the window back, right-click for
  Show window / Quit). A desktop notification reports when a session ends.
- The main window remembers your checked games, mode and window size between
  runs. Statistics of finished sessions are in the settings menu.
- Card drops are limited per game; new cards may appear when you add new
  games, refund one, or receive booster packs.
- The log file is `~/.config/steam-game-farmer/steam-game-farmer.log`.
- Config: `~/.config/steam-game-farmer/config.toml` (see `--example-config`).
- Automating card drops may violate the Steam Subscriber Agreement - use at
  your own risk.

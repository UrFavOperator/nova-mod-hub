# NOVA — Nuclear Option Volunteer Archive

An open mod browser and installer for **Nuclear Option**, on Windows and Linux.

NOVA searches GitHub, Nexus Mods and the Steam Workshop for Nuclear Option mods, including mods made for older game
versions, and links each one to its original page and authors. Safe browsing (on by default) hides mods confirmed
as malicious, stolen or EULA-breaking, and tags everything else so you can filter it.

> This project is an unofficial community modification and is not affiliated with, sponsored by, or endorsed by
> Shockfront Studios Pty Ltd. Original Nuclear Option assets, vehicle designs, audio, and code are Copyright
> Shockfront Studios Pty Ltd 2026. All rights reserved. Nuclear Option, the Nuclear Option logo, Shockfront Studios,
> the Shockfront Studios logo, and all associated logos, illustrations, images, names, vehicles, aircraft, locations,
> weapons, characters, and the distinctive likeness thereof, are either ® or ™, and/or © Shockfront Studios Pty Ltd,
> variably registered around the world. Developed and published by Shockfront Studios Pty Ltd. All other trademarks,
> logos, and copyrights are property of their respective owners.

## Features

- **Game tab.** Shows the installed Nuclear Option version (read from the game files, e.g. `0.35`), the Steam
  build and Steam's name for it (`0.35.1`, or `0.35.1+` for a later hotfix), whether Steam has a newer build,
  when this game version came out, and the Unity version. It also shows the mod loader's state and what
  BepInEx reported the last time the game ran: plugins loaded, errors, and mods that say they target another
  game version.
- **Mod loader setup.** **SET UP MOD LOADER** (Game tab or Settings) installs BepInEx 5 and ConfigurationManager
  (F1 in game) on a fresh game, or updates whichever is out of date. Plugins, configs and patchers are kept;
  duplicate ConfigurationManager copies are replaced. On Linux it checks the Proton launch option and copies it
  for you if it's missing.
- **Outdated mod warnings.** Mods that may not work with the installed game get a **⚠ OUTDATED** badge, a
  warning on their page, a count in My Hangar and the Game tab, and a prompt before installing (turn it off in
  Settings). A version counts as up to date when its release notes name the current game version or it was
  released after that version came out; otherwise NOVA falls back to the registry's "built for" version and the
  mod's last change. Liveries, missions and Workshop items aren't flagged. When the game updates to a new
  version, NOVA tells you how many installed mods may be affected.
- **Safe browsing.** On by default. It hides (and won't install) mods the maintainers confirmed as malicious,
  using stolen assets or breaking the Nuclear Option EULA, and mods held for review after 3 or more players
  reported them as malicious. **Settings → Safety → Unsafe browsing** (off by default) shows and allows everything,
  the way NOVA worked before 1.8, still with warnings before you install a reported mod.
- **Tags and FILTERS.** Mods are tagged UNREVIEWED (not in a registry), NO SOURCE LINK (Nexus mods without a link
  to their code), SINGLE PLAYER ONLY, AI-ASSISTED, REPORTED, KNOWN BUGS and MAY BE OUTDATED. **⛉ FILTERS** above
  any grid hides mods with the tags you pick.
- **Single player only.** Mods that give an advantage over other players (cheats, god mode, trainers, unlimited
  ammo, fuel or funds, aimbots, auto-lock...) are filed under **SINGLE PLAYER ONLY**, and the card and mod page say
  exactly what the mod does. Use them in single player, or on a server whose host runs and enables them.
- **Player reports.** **⚑ REPORT A PROBLEM** on a mod page (or right-click a card) reports a mod as malicious,
  as having a known bug, as an unfair advantage, as using stolen assets, as breaking the EULA, or as undeclared AI
  use. Each report is a public issue on
  [nova-catalog](https://github.com/UrFavOperator/nova-catalog/issues), so it needs a GitHub account and each
  account counts once per mod. A workflow tallies them into `reports.json`; every NOVA shows the counts on cards
  and mod pages, lists the reports, warns before installing a reported mod and tells you if one you installed gets
  reported. One or two malicious reports show as unverified; three or more hold the mod for review. A
  maintainer's `confirmed` label makes a report stick: confirmed malicious, stolen assets or EULA breaches hide the
  mod, confirmed unfair advantage moves it to SINGLE PLAYER ONLY, and confirmed undeclared AI marks it AI-ASSISTED.
  Close your issue to take a report back. NOVA opens the pre-filled issue in your browser; with a
  GitHub token in Settings that has the `public_repo` scope, it files the report directly.
- **Favorite and block creators.** ☆ FAVORITE CREATOR / ⊘ BLOCK CREATOR on a mod page (or right-click a card).
  Favorite creators get a ★ on their mods and a **★ FAVORITE CREATORS** filter in the archive and liveries.
  Blocked creators' mods are hidden there (installed ones stay in My Hangar). Manage both in Settings → Creators.
- **GitHub discovery.** NOVA runs several GitHub searches (names, descriptions, topics and READMEs). Repos that
  only mention the game in their README are kept only after NOVA reads that README and confirms it's a mod.
  You can add your own searches in Settings.
- **Nexus Mods and Steam Workshop.** Nexus mods are listed with their files and descriptions. Pick
  *Steam Workshop* in Browse to search the whole Workshop live, with infinite scroll.
- **Liveries tab.** Browse every Workshop livery by aircraft, see the liveries you've subscribed to grouped by
  plane, and keep favorites. Subscribing happens in Steam; NOVA watches the Workshop folder and updates on its own.
- **Choose a version.** Every mod page lists all published versions (registry artifacts, GitHub releases and
  assets, Nexus files, and a repository snapshot), so you can install an older one or switch between versions.
- **Launch the game** from the sidebar through Steam. On Linux, NOVA checks your Steam launch options first and
  warns you if BepInEx wouldn't load.
- **Plugins folder scan.** NOVA matches what's already in `BepInEx/plugins` to known mods and tracks it in
  My Hangar. Anything it can't recognise is tracked as a local mod. It runs on startup and from My Hangar.
- **Theme colors.** Settings → Appearance has RGB sliders and a hex box for the primary and accent colors,
  plus presets. Changes apply instantly.
- **Categories.** Mods are sorted into Planes, Ships, Maps, Missions, Weapons, Gameplay, Sandbox, Toys and Tools.
  If a mod lands in the wrong place, use *File under:* on its page to move it. NOVA remembers your choice.
- **Quick install.** Hover any card and hit INSTALL (or SUBSCRIBE / UPDATE) without opening the mod page.
  Right-click a card for more actions. Sort by **Newest mods** to see what was just published.
- **Sharing.** SHARE on a mod page (or right-click → Share link) copies a link to the mod. **Invite a friend**
  in the sidebar copies a link to download NOVA.
- **Mod packs.** My Hangar → **EXPORT PACK** → **COPY CODE** gives a code like `NOVA-YQ4G-N2K0-88J1-…`
  (2–3 characters per mod) named after the username in Settings. A friend enters it in **IMPORT PACK** and
  NOVA installs the same versions from each mod's GitHub page. Mods newer than the shared list fall back to a
  full `nova://pack/` link. Nexus mods go to Favorites; hand-installed files and Workshop items aren't included.
- **Shared mod list.** `.github/workflows/catalog.yml` rebuilds the mod list every 6 hours and publishes it to the
  public [nova-catalog](https://github.com/UrFavOperator/nova-catalog) repo. NOVA downloads it instead of searching
  GitHub (Settings → GitHub has a switch to search yourself). Every GitHub/Nexus mod gets a permanent number there,
  which is what pack codes are made of. The job needs a `CATALOG_DEPLOY_KEY` secret: an SSH key with write access
  to nova-catalog.
- **Developer mode** (`"developer": true` in settings.json) adds Settings → Developer. With a token that has
  Contents: read/write on nova-catalog and Actions: read/write on nova-mod-hub, **POST MY MODS** adds installed
  mods or versions the shared list is missing (`extras.json`) and rebuilds it in about 2 minutes, so every code
  works; COPY CODE offers to do this automatically. PUBLISH stores a pack under a code like `PACK-K7QX`, and
  PUBLISH CATEGORY FIXES shares your FILE UNDER changes with everyone.
- **NOVA updates.** NOVA checks for a newer release when it starts (Settings → NOVA → CHECK FOR UPDATES to check
  now). **UPDATE NOVA** downloads it, swaps it in and restarts. If the repo is private, the GitHub token in
  Settings needs read access to `UrFavOperator/nova-mod-hub` (fine-grained token, Contents: read-only).
- **Mod pages.** Each page shows an image gallery (from the README, release notes, release image assets and the
  registry), the README, author credits with links, the original GitHub link, and **aircraft specs** when the
  README has them (speed, thrust, range, armament, and so on).
- **One-click install** straight from GitHub into your game folder:
  - `.dll`, `.nobp`, `.zip` and `.7z` packages.
  - Archives are placed according to their layout: `BepInEx/…`, `plugins/…`, `Missions/…`, or their own
    folder under `BepInEx/plugins/<ModName>/`.
  - NOVA records every file it places, so uninstalling removes exactly those files.
  - SHA-256 is checked whenever the author or registry published a hash.
  - Dependencies such as Blueprinter are offered and installed first.
  - If BepInEx 5 is missing, NOVA offers to set up the mod loader first.
- **My Hangar.** Shows everything you installed, checks for updates, opens the plugins and missions folders,
  and lists anything in `plugins` that you installed by hand.
- **Favorites.** Click ♡ on any card, installed or not, then browse your favorites with the same search and
  category filters. Favorites are stored offline, so they still show if a repo disappears.
- **Optional registry metadata.** Turn on NOMNOM metadata in Settings to get download counts, verified hashes
  and dependency information. It's used only to add information and never to hide mods. Mods that aren't in a
  registry get an "UNREVIEWED" badge and a one-time reminder to check the source.

## Run from source

Requires Python 3.10 or newer.

```bash
./run.sh            # Linux
run.bat             # Windows
```

The first run creates `.venv` and installs `PySide6` and `py7zr`.

## Build an installable app

```bash
pip install -r requirements.txt pyinstaller
python packaging/build.py          # -> dist/NOVA/
```

- **Linux:** run `packaging/install-linux.sh` to install into `~/.local` with an app-menu entry
  (`--uninstall` removes it).
- **Windows:** compile `packaging/nova.iss` with [Inno Setup](https://jrsoftware.org/isinfo.php) to get
  `dist/NOVA-Setup-x.y.z.exe`, with Start-menu and desktop shortcuts and an uninstaller.
- **CI:** `.github/workflows/build.yml` builds both platforms when you push a `v*` tag and attaches the
  installers to the GitHub release.

## Nexus Mods downloads

Nexus only gives direct download links to Premium accounts. With a Premium API key in Settings, NOVA installs
Nexus files in one click. Without one, NOVA opens the file's page in your browser. Click *Manual download*
there and NOVA installs the file as soon as it lands in your Downloads folder. You can also use
*Install from file…* on the mod page.

## Linux / Proton notes

- NOVA finds the game in your Steam libraries, including Flatpak and Snap Steam. Missions go to the Proton prefix:
  `steamapps/compatdata/2168680/pfx/drive_c/users/steamuser/AppData/LocalLow/Shockfront/NuclearOption/Missions`.
- For BepInEx to load under Proton, set this Steam launch option for Nuclear Option:
  `WINEDLLOVERRIDES="winhttp=n,b" %command%`
- Qt needs `libxcb-cursor0` on X11. If NOVA exits with *"Could not load the Qt platform plugin xcb"*,
  run `sudo apt install libxcb-cursor0`. Release builds already bundle this library.
- A few `.7z` mods use compression that pure Python can't decode. NOVA then falls back to the system
  `7z` (`p7zip-full` on Linux, or 7-Zip on Windows).

## GitHub rate limits

Without a token, GitHub allows 60 API calls per hour and 10 searches per minute. NOVA caches everything on disk
(searches for 6 hours, READMEs for 1 day, images for 1 week) and fetches READMEs and images through
`raw.githubusercontent.com`, which doesn't count against the API limit. If you browse a lot, add a
[personal access token](https://github.com/settings/tokens) in Settings. It needs no scopes.

## Where things are stored

| | Windows | Linux |
|---|---|---|
| Settings, library, favorites | `%APPDATA%\NOVA` | `~/.local/share/nova-mod-hub` |
| Cache | `…\cache` | `…/cache` |

## Code layout

```
nova/
  config.py      paths, settings, Steam/Proton game detection
  github.py      GitHub REST + raw client with disk cache and rate-limit handling
  catalog.py     discovery, relevance filter, categoriser, README image/spec parsing
  installer.py   package selection, download, verify, place, uninstall, BepInEx + ConfigurationManager
  game.py        installed game version, Steam builds, mod-vs-game compatibility
  reports.py     player reports: filing them as nova-catalog issues and tallying them
  build_reports.py  python -m nova.build_reports: writes reports.json (run by nova-catalog's workflow)
  ui/            PySide6 interface (theme, painted widgets, pages, main window)
packaging/       PyInstaller build, Inno Setup script, Linux installer
```

## Credits and license

NOVA is released under the [MIT License](LICENSE).

Mods belong to their authors, and NOVA links back to each original page. NOVA downloads, but doesn't include,
[BepInEx](https://github.com/BepInEx/BepInEx) (LGPL-2.1) and
[BepInEx.ConfigurationManager](https://github.com/BepInEx/BepInEx.ConfigurationManager) (LGPL-3.0). NOVA isn't
affiliated with Shockfront Studios or the NOMNOM / NOMM projects; see the notice at the top of this page.

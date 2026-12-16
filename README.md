# Synkodi

A personal Kodi repository that installs **everything in one go** and keeps several Firesticks in sync:

- **Stream4Me** (`plugin.video.s4me`): mirror of the official installer from
  https://stream4me.github.io. On first start it downloads the full add-on from the `stable` branch and then updates itself.
  The build always fetches the latest official installer (a daily GitHub Action rebuilds `docs/`).
- **World Live TV Helper** (`plugin.video.wltvhelper`): live TV, EPG and logos. Not copied here: the repository points
  straight at the official WorldLiveTV repo, so updates come from the source.
- **AutoCompletion** (`plugin.program.autocompletion`): search suggestions for the on-screen keyboard, from the official Kodi repo.
- Dependencies (`script.module.requests`, `inputstreamhelper`, `routing`, ...) come from the official Kodi repo.
- **Config sync** between Firesticks through a private GitHub repo (see below).

Tested with Kodi 21.3 on Fire TV Stick (Python 3); structure is compatible with Kodi 19+.

## Installing on a Firestick (once)

1. **Settings -> System -> Add-ons -> Unknown sources: ON**.
2. **Settings -> File manager -> Add source -> `<None>`**, enter `https://synkodi.locu.uk/`, name it `synkodi`.
3. **Add-ons -> Install from zip file -> synkodi -> the `repository.synkodi` zip**.
4. A minute later Kodi asks "Add-on required: Synkodi": **Yes**, then **OK** on the list of add-ons (Synkodi, Stream4Me, World Live TV Helper, AutoCompletion, dependencies). When Stream4Me asks for the version, pick **release**. Nothing else to install: the repository installs Synkodi by itself. Step-by-step with details: [wiki](https://github.com/xlocux/synkodi/wiki/Install).
5. About 15 seconds later the initial Stream4Me setup starts.

Synkodi is a *program* add-on: find it under **Add-ons -> Program add-ons**. From there you can sync, check add-on status and open the settings.

## Syncing between Firesticks

Synkodi keeps several Firesticks aligned through a **private GitHub repo** (e.g. `xlocux/synkodi-config`, create it empty):

| What | How |
|---|---|
| Kodi favourites | read/written through JSON-RPC, three-way merge (additions and removals from both devices are kept) |
| Stream4Me series/movies | the `videolibrary` folder (`.strm`, `.nfo`, `.json`) under `addon_data/plugin.video.s4me` |
| Watched state and **resume points** | Stream4Me `viewed` table in `db.sqlite`, exported as `s4me/viewed.json`, merged per key (the furthest position wins) |
| Add-on settings, `sources.xml` | files under `special://profile/` as listed in `synkodi.json`; if two devices change the same file the remote one wins and the local copy is saved in `addon_data/script.synkodi/conflicts/` |

The GitHub token is kept in Kodi's app-private folder (not in the shared `Android/data` area, where other apps and adb can read it) and is **never synced**; the setting only shows `(stored privately)`.

Safety and resource limits (all local, the remote manifest cannot lift them):
- only `sources.xml`, the Stream4Me / World Live TV Helper data folders and the skin / custom-menu settings (`skin.*`, `script.skinshortcuts`) can be written, whatever `synkodi.json` says;
- a sync that would delete more than `max_deletes` files (default 50), or that would empty favourites / watched state, is refused and you are notified;
- file contents are read only when needed, the first-sync zip goes to disk, and `state.json` is written once per sync;
- a light sync costs a single request when nothing changed on GitHub or on the device;
- only one sync runs at a time; conflict backups older than 30 days are deleted.

- **Full sync** (all files): at start-up and every N minutes (default 30).
- **Light sync** (favourites + watched/resume points only, a few seconds): when playback stops, at start-up and every minute,
  so a film stopped halfway resumes at the same point on the other Firestick.
- The Fire TV sleeps after a while and stops Kodi: syncing only happens while Kodi is running.

### Setup
1. On GitHub create the private repo `synkodi-config` and a **fine-grained token** with *Contents: Read and write* on that repo only.
2. On every Firestick: **Synkodi -> Enter GitHub token from phone (QR code)**: scan the QR code with your phone and paste the token into the web form (no typing with the remote). You can also use **Configure** to type repo, token and device name by hand. Both are available from the add-on settings too, together with **Uninstall Synkodi...** (it never touches the repository or other add-ons' data; the token and sync state are removed only if you choose so).
   The QR page runs over plain HTTP on your local network, behind a one-time random address, and closes after the first save or 5 minutes; the token is checked against GitHub before it is stored.
3. First Firestick: **Sync now** (creates the manifest and uploads). Other Firesticks: **Receive only** the first time, then it is automatic.

Restart Kodi after receiving add-on settings. To change what is synced edit `synkodi.json` in the config repo
(example in `config-repo-template/`).

## Optional tools

Under **Synkodi -> Tools** (add-on settings) and in the Synkodi menu:

- **Clean up**: deletes Kodi's temp files, downloaded add-on packages and scraper caches (replaces EZ Maintenance+; library, settings and add-ons are untouched, logs are kept).
- **Type on the keyboard from your phone** (off by default): while Kodi's on-screen keyboard is open, a small QR code appears on it. Scan it, type on the phone, and the text appears in the keyboard (Enter sends OK). Stream4Me's saved searches (its search history, whoever typed them) show up under the field as tap-to-fill buttons. Same rules as the token page: plain HTTP on the local network, one-time random address, the server runs only while the keyboard is open. Checks the keyboard once a second while enabled.
- **Phone remote** (off by default): a web page for your phone with *Resume where I left off*, search (Stream4Me global search: all / films / series), *New films / New series*, *Live TV* by channel name (World Live TV Helper channels), an *Apps* launcher (video add-ons and scripts), now playing with ±30 s / play-pause / stop, volume, arrows and a *Continue watching* list. Turn it on under Tools, then **Show the phone remote QR code**, scan it once and bookmark the page. The address is fixed (port 8765) and contains a long random secret kept in Kodi's private folder; plain HTTP on the local network, and the page can only run a fixed list of commands. "Resume" replays what last started playing from a plug-in or `.strm` (remembered by Synkodi in one small file, `lastplayed.json`), then falls back to Stream4Me's own watch history.
- **Quit Kodi**: closes Kodi from the menu. *Add "Quit Kodi" to the favourites* (Tools) lets a skin show it in its main menu.
- The metadata scrapers need their cache folder `special://temp/scrapers/<id>`, which Kodi empties at start and the scrapers cannot recreate; Synkodi keeps those folders present (without them the TMDb scan stops at 15%).

## Layout

```
src/repository.synkodi/   repository add-on (sources: Synkodi, official WorldLiveTV)
src/script.synkodi/       meta add-on: depends on Stream4Me, WLTV Helper, AutoCompletion; sync engine
vendor/S4Me-installer.zip fallback copy of the official Stream4Me installer (GPL v3)
tools/build_repo.py       builds docs/ (addons.xml, zips, md5, index.html)
site/img/                 screenshots for the public page and the wiki
tools/site.html           template of the public page (docs/index.html)
wiki/                     source of the GitHub wiki pages
LICENSE                   GPL-3.0-or-later
tests/test_sync.py        sync engine tests (fake GitHub, simulated Firesticks)
docs/                     what GitHub Pages serves (https://synkodi.locu.uk/)
.github/workflows/        daily rebuild with the latest Stream4Me installer
```

To publish a change: bump `version` in `addon.xml`, run `python3 tools/build_repo.py`, commit and push.
Tests: `python tests/test_sync.py`.

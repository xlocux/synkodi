# Synkodi

A personal Kodi repository that installs **everything in one go** and keeps several Firesticks in sync:

- **Stream4Me** (`plugin.video.s4me`): mirror of the official installer from
  https://stream4me.github.io. On first start it downloads the full add-on from the `stable` branch and then updates itself.
  The build always fetches the latest official installer (a daily GitHub Action rebuilds `docs/`).
- **World Live TV Helper** (`plugin.video.wltvhelper`): live TV, EPG and logos. Not copied here: the repository points
  straight at the official WorldLiveTV repo, so updates come from the source.
- **EZ Maintenance+** (`script.ezmaintenanceplus`): also read directly from the peno64 repository.
- **AutoCompletion** (`plugin.program.autocompletion`): search suggestions for the on-screen keyboard, from the official Kodi repo.
- Dependencies (`script.module.requests`, `inputstreamhelper`, `routing`, ...) come from the official Kodi repo.
- **Config sync** between Firesticks through a private GitHub repo (see below).

Tested with Kodi 21.3 on Fire TV Stick (Python 3); structure is compatible with Kodi 19+.

## Installing on a Firestick (once)

1. **Settings -> System -> Add-ons -> Unknown sources: ON**.
2. **Settings -> File manager -> Add source -> `<None>`**, enter `https://xlocux.github.io/synkodi/`, name it `synkodi`.
3. **Add-ons -> Install from zip file -> synkodi -> `repository.synkodi-1.0.2.zip`**.
4. **Add-ons -> Install from repository -> Synkodi Repository -> Program add-ons -> Synkodi -> Install**.
   Kodi lists the add-ons it will install together (Stream4Me, World Live TV Helper, EZ Maintenance+, AutoCompletion, dependencies): confirm with OK.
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

The token lives in `addon_data/script.synkodi/` and is **never synced**.

- **Full sync** (all files): at start-up and every N minutes (default 30).
- **Light sync** (favourites + watched/resume points only, a few seconds): when playback stops, at start-up and every minute,
  so a film stopped halfway resumes at the same point on the other Firestick.
- The Fire TV sleeps after a while and stops Kodi: syncing only happens while Kodi is running.

### Setup
1. On GitHub create the private repo `synkodi-config` and a **fine-grained token** with *Contents: Read and write* on that repo only.
2. On every Firestick: **Synkodi -> Enter GitHub token from phone (QR code)**: scan the QR code with your phone and paste the token into the web form (no typing with the remote). You can also use **Configure** to type repo, token and device name by hand. Both are available from the add-on settings too, together with **Uninstall Synkodi...**.
3. First Firestick: **Sync now** (creates the manifest and uploads). Other Firesticks: **Receive only** the first time, then it is automatic.

Restart Kodi after receiving add-on settings. To change what is synced edit `synkodi.json` in the config repo
(example in `config-repo-template/`).

## Layout

```
src/repository.synkodi/   repository add-on (4 sources: Synkodi, official WorldLiveTV, peno64, ...)
src/script.synkodi/       meta add-on: depends on Stream4Me, WLTV Helper, EZ Maintenance+, AutoCompletion; sync engine
vendor/S4Me-installer.zip fallback copy of the official Stream4Me installer (GPL v3)
tools/build_repo.py       builds docs/ (addons.xml, zips, md5, index.html)
tests/test_sync.py        sync engine tests (fake GitHub, simulated Firesticks)
docs/                     what GitHub Pages serves (https://xlocux.github.io/synkodi/)
.github/workflows/        daily rebuild with the latest Stream4Me installer
```

To publish a change: bump `version` in `addon.xml`, run `python3 tools/build_repo.py`, commit and push.
Tests: `python tests/test_sync.py`.

# Sync between devices

Optional. Keeps favourites, the Stream4Me library, resume points and add-on settings the same on every TV. It goes through **your own private GitHub repository**: there is no Synkodi server. You need a free GitHub account.

## 1. Create a private repository (once)

1. Sign in at [github.com](https://github.com), then open [github.com/new](https://github.com/new).
2. **Repository name**: `synkodi-config` (any name works).
3. Select **Private**. Leave everything else empty (no README, no .gitignore, no license).
4. **Create repository**. Remember its full name: `your-username/synkodi-config`.

> It must be private: it holds your settings and watch history.

## 2. Create an access token (once)

The token lets Synkodi write to that one repository and nothing else.

1. Open [github.com/settings/personal-access-tokens/new](https://github.com/settings/personal-access-tokens/new) (*Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*).
2. **Token name**: `synkodi`. **Expiration**: pick one (e.g. 1 year; you will need a new token then).
3. **Repository access** → **Only select repositories** → choose `synkodi-config`.
4. **Permissions → Repository permissions → Contents → Read and write**. Leave the rest as it is.
5. **Generate token** and **copy it now**: GitHub shows it only once.

## 3. Give them to Synkodi (every TV)

1. On the TV: **Add-ons → Program add-ons → Synkodi → Enter GitHub token from phone (QR code)**.
2. Scan the QR code with your phone (same Wi-Fi), paste the token in the page, fill in the repository (`your-username/synkodi-config`) and a device name (e.g. `Living room`), then save. Synkodi checks the token with GitHub before storing it.
3. **First TV**: **Sync now**. **Every other TV**: **Receive only** once, then it is automatic.

Prefer the remote? **Configure** lets you type repository, token and name by hand.

## What is synced

Favourites, the Stream4Me library and resume points, Stream4Me and World Live TV settings, and **the menus**: skin settings (which home buttons show) and custom menu entries. Not synced: audio/video settings of each TV (`guisettings.xml`), passwords, keymaps.

## Menus between TVs

Set up the menus on one TV (*Settings → Interface → Skin*: which home buttons show) and the others follow.

1. On the TV you changed: **Synkodi → Sync now**.
2. On the other TV: **Synkodi → Sync now** (or **Receive only**), then restart Kodi so the skin reads it.

Skip step 1 and 2 and it still happens by itself: the full sync runs at start and every 30 minutes. The light sync (every minute) only covers favourites and resume points.

## What happens next

- Light sync (resume points, favourites): when playback stops, and every minute.
- Full sync (everything else, menus included): at start and every 30 minutes (configurable), or **Sync now**.
- The token stays on the device and is never synced.
- A sync that would delete too much is refused and you are notified.

## Problems

- *Bad credentials / 404*: wrong repository name, or the token has no access to it. Check step 2.
- *Token expired*: create a new one (step 2) and enter it again (step 3).

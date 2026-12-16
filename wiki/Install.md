# Install

You need: Kodi 19 or newer (tested on 21.3, Fire TV Stick), an internet connection and the remote. About 5 minutes.

## 1. Allow add-ons from outside the official list (once)

**Settings** (gear icon, top left) → **System** → **Add-ons** → turn on **Unknown sources** → **Yes** on the warning.

> No **System** entry? Set the settings level to *Standard* or *Advanced*: the gear icon at the bottom left of the System page cycles it.

## 2. Add the Synkodi source (once)

1. **Settings** → **File manager** → **Add source**.
2. Select **\<None\>**, type `https://synkodi.locu.uk/` and press **OK**.
3. Name the source `synkodi` and press **OK**.

## 3. Install the zip

1. **Add-ons** (main menu) → **Install from zip file**. *(First time Kodi may ask for permission: **Settings** and then allow it, go back.)*
2. Choose **synkodi**, then `repository.synkodi-x.y.z.zip`.
3. Wait for the *Synkodi Repository add-on installed* message (top right).

## 4. Let it finish by itself

About a minute later Kodi asks **"Add-on required: Synkodi, download this add-on?"**: choose **Yes**. Then:

1. Kodi shows the list of add-ons to install together (Synkodi, Stream4Me, World Live TV Helper, AutoCompletion, their dependencies): press **OK**.
2. Stream4Me asks **"Choose the version of S4Me to install"**: choose **release (stable version)**.
3. Stream4Me downloads its content (progress at the top right, it takes a few minutes): leave Kodi running.
4. Synkodi shows **Installation complete**.

Nothing else to install: the repository adds Synkodi, and Synkodi adds the rest.

## Check it worked

**Add-ons** → **Video add-ons** should list **Stream4Me** and **World Live TV**. **Program add-ons** lists **Synkodi**.

## Next

- Several devices? You need a private GitHub repository and a token: [Sync between devices](Sync)
- Control Kodi from your phone: [Phone remote](Phone-remote)

Something wrong? See [Troubleshooting](Troubleshooting).

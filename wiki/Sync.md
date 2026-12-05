# Sync between devices

Needs a **private** GitHub repo (empty) and a **fine-grained token** with *Contents: Read and write* on that repo only.

1. On each TV: **Synkodi → Enter GitHub token from phone (QR code)**, scan, paste the token.
2. First TV: **Sync now**. Other TVs: **Receive only** once, then it is automatic.

Synced: favourites, Stream4Me library, resume points, add-on settings.

- Light sync (resume points, favourites): when playback stops, and every minute.
- Full sync: at start and every 30 minutes (configurable).
- The token stays on the device and is never synced.
- A sync that would delete too much is refused and you are notified.

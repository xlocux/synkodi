# -*- coding: utf-8 -*-
"""At start-up: initial setup (once) and automatic sync.

- full (files, library, settings): at start-up and every `sync_interval` minutes
- light (favourites + watched/resume points): at start-up, on every playback stop/end
  and every minute, so a movie stopped halfway resumes at the same point on the other device
"""
import os
import sys
import time

import xbmc
import xbmcvfs

# The TMDb scrapers create their cache folder with a non-recursive mkdir, and Kodi empties
# special://temp around start-up: without this parent folder every scan fails (stuck at 15%).
# Created first, before the slower imports, and re-created in the loop (a stat every 5 s).
SCRAPERS = xbmcvfs.translatePath('special://temp/scrapers')
os.makedirs(SCRAPERS, exist_ok=True)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))

from synkodilib import app, sync  # noqa: E402
from synkodilib.setup import first_run_setup  # noqa: E402

LITE_EVERY = 60         # seconds
AFTER_PLAYBACK = 8      # give Stream4Me time to write the resume point


class Watcher(xbmc.Player):
    def __init__(self):
        xbmc.Player.__init__(self)
        self.due = 0

    def _stopped(self):
        self.due = time.time() + AFTER_PLAYBACK

    def onPlayBackStopped(self):
        self._stopped()

    def onPlayBackEnded(self):
        self._stopped()


def mode():
    return sync.MODE_PULL if app.addon().getSettingBool('auto_pull_only') else sync.MODE_BOTH


def enabled():
    return app.addon().getSettingBool('auto_sync') and app.configured()


monitor = xbmc.Monitor()
# let Kodi finish starting up
if not monitor.waitForAbort(15):
    first_run_setup()
    watcher = Watcher()
    next_full = 0
    next_lite = 0
    while not monitor.abortRequested():
        os.makedirs(SCRAPERS, exist_ok=True)
        now = time.time()
        full = now >= next_full
        lite = bool(watcher.due and now >= watcher.due) or (now >= next_lite and not watcher.isPlaying())
        if (full or lite) and not enabled():
            next_full = next_lite = now + 60        # not set up yet: look again in a minute
            watcher.due = 0
        elif full:
            app.run_sync(mode(), quiet=True)
            minutes = max(5, app.addon().getSettingInt('sync_interval') or 30)
            next_full = time.time() + minutes * 60
            next_lite = time.time() + LITE_EVERY
        elif lite:
            watcher.due = 0
            app.run_sync(mode(), quiet=True, lite=True)
            next_lite = time.time() + LITE_EVERY
        if monitor.waitForAbort(5):
            break

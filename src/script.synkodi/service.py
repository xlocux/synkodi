# -*- coding: utf-8 -*-
"""At start-up: initial setup (once) and automatic sync.

- full (files, library, settings): at start-up and every `sync_interval` minutes
- light (favourites + watched/resume points): at start-up, on every playback stop/end
  and every minute, so a movie stopped halfway resumes at the same point on the other device
"""
import os
import sys
import threading
import time

import xbmc
import xbmcvfs

# The metadata scrapers (TMDb...) create their cache folder temp/scrapers/<id> with a non-recursive
# mkdir that fails here, and Kodi empties temp at start-up: without these folders every library
# scan stops at 15%. Created first (the scan starts at boot) and re-created in the loop (a stat each).
SCRAPER_DIRS = [os.path.join(xbmcvfs.translatePath('special://temp/scrapers'), n)
                for base in ('special://home/addons', 'special://xbmc/addons')
                for n in (os.listdir(xbmcvfs.translatePath(base)) if os.path.isdir(xbmcvfs.translatePath(base)) else [])
                if n.startswith('metadata.')]


def keep_scraper_dirs():
    for d in SCRAPER_DIRS:
        os.makedirs(d, exist_ok=True)


keep_scraper_dirs()


def _keep_early():
    # Kodi empties temp while it starts and the first scan runs ~15 s after boot, before the main
    # loop below is reached: for the first 90 s the folders are re-created every half second.
    end = time.time() + 90
    while time.time() < end:
        time.sleep(0.5)
        keep_scraper_dirs()


threading.Thread(target=_keep_early, daemon=True).start()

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

    def onAVStarted(self):
        try:
            from synkodilib import lastplayed
            lastplayed.record()
        except Exception as e:
            xbmc.log('[Synkodi] last played: %s' % e, xbmc.LOGWARNING)

    def onPlayBackStopped(self):
        self._stopped()

    def onPlayBackEnded(self):
        self._stopped()


def mode():
    return sync.MODE_PULL if app.addon().getSettingBool('auto_pull_only') else sync.MODE_BOTH


def phone_keyboard(session, wanted):
    """Show the QR code while Kodi's keyboard is open, remove it when it closes (or the option is off)."""
    is_open = wanted and xbmc.getCondVisibility('Window.IsActive(virtualkeyboard)')
    if is_open and session is None:
        try:
            from synkodilib import phonekb
            return phonekb.Session()
        except Exception as e:
            xbmc.log('[Synkodi] phone keyboard: %s' % e, xbmc.LOGWARNING)
    elif session is not None and not is_open:
        session.close()
        return None
    return session


def phone_remote(current, wanted):
    """Start or stop the phone remote's web server when the option changes."""
    if wanted and current is None:
        try:
            from synkodilib import remote
            return remote.Remote()
        except Exception as e:      # e.g. the port is taken
            xbmc.log('[Synkodi] phone remote: %s' % e, xbmc.LOGWARNING)
    elif current is not None and not wanted:
        current.stop()
        return None
    return current


def enabled():
    return app.addon().getSettingBool('auto_sync') and app.configured()


monitor = xbmc.Monitor()
# let Kodi finish starting up
if not monitor.waitForAbort(15):
    first_run_setup()
    watcher = Watcher()
    next_full = 0
    next_lite = 0
    keyboard = None         # phone-keyboard session while Kodi's keyboard is open (optional tool)
    phone_kb, kb_checked, remote_srv = False, 0, None
    while not monitor.abortRequested():
        keep_scraper_dirs()
        now = time.time()
        if now - kb_checked > 30:
            a = app.addon()
            kb_checked, phone_kb = now, a.getSettingBool('phone_keyboard')
            remote_srv = phone_remote(remote_srv, a.getSettingBool('web_remote'))
        if phone_kb or keyboard:
            keyboard = phone_keyboard(keyboard, phone_kb)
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
        if monitor.waitForAbort(1 if phone_kb else 5):
            break

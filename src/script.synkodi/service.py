# -*- coding: utf-8 -*-
"""All'avvio: configurazione iniziale (una volta) e sincronizzazione automatica.

- completa (file, videoteca, impostazioni): all'avvio e ogni `sync_interval` minuti
- leggera (preferiti + visti/punti di ripresa): all'avvio, a ogni stop/fine riproduzione
  e ogni minuto, cosi' un film fermato a meta' riparte dallo stesso punto sull'altra Firestick
"""
import os
import sys
import time

import xbmc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))

from synkodilib import app, sync  # noqa: E402
from synkodilib.setup import first_run_setup  # noqa: E402

LITE_EVERY = 60         # secondi
AFTER_PLAYBACK = 8      # lascia a Stream4Me il tempo di scrivere il punto di ripresa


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
# lascia a Kodi il tempo di finire l'avvio
if not monitor.waitForAbort(15):
    first_run_setup()
    watcher = Watcher()
    next_full = 0
    next_lite = 0
    while not monitor.abortRequested():
        now = time.time()
        if enabled():
            if now >= next_full:
                app.run_sync(mode(), quiet=True)
                minutes = max(5, app.addon().getSettingInt('sync_interval') or 30)
                next_full = time.time() + minutes * 60
                next_lite = time.time() + LITE_EVERY
            elif watcher.due and now >= watcher.due:
                watcher.due = 0
                app.run_sync(mode(), quiet=True, lite=True)
                next_lite = time.time() + LITE_EVERY
            elif now >= next_lite and not watcher.isPlaying():
                app.run_sync(mode(), quiet=True, lite=True)
                next_lite = time.time() + LITE_EVERY
        if monitor.waitForAbort(3):
            break

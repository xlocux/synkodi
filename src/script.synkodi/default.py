# -*- coding: utf-8 -*-
"""Synkodi: sincronizzazione config/preferiti/serie via GitHub e stato addon."""
import os
import sys

import xbmc
import xbmcgui

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))

from synkodilib import app, sync  # noqa: E402
from synkodilib.setup import ADDONS, first_run_setup  # noqa: E402


def status():
    labels = []
    for addon_id, name in ADDONS:
        ok = xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id)
        labels.append('%s  [%s]' % (name, 'OK' if ok else 'MANCANTE'))
    labels.append('Rilancia configurazione iniziale di tutti')
    sel = xbmcgui.Dialog().select('Stato addon', labels)
    if sel == len(ADDONS):
        first_run_setup(force=True)
    elif 0 <= sel < len(ADDONS):
        addon_id = ADDONS[sel][0]
        if xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
            xbmc.executebuiltin('RunAddon(%s)' % addon_id)
        else:
            xbmc.executebuiltin('InstallAddon(%s)' % addon_id, True)


MENU = [
    ('Sincronizza ora (invia e ricevi)', lambda: app.run_sync(sync.MODE_BOTH)),
    ('Solo ricevi dal repo (nuova Firestick)', lambda: app.run_sync(sync.MODE_PULL)),
    ('Stato addon / reinstalla', status),
    ('Configura (GitHub)', lambda: app.addon().openSettings()),
]

sel = xbmcgui.Dialog().select('Synkodi', [m[0] for m in MENU])
if sel >= 0:
    MENU[sel][1]()

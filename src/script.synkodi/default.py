# -*- coding: utf-8 -*-
"""Synkodi: config/favourites/series sync through GitHub, and add-on status."""
import os
import sys

import xbmc
import xbmcgui

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))

from synkodilib.setup import ADDONS  # noqa: E402  (light module)


# Heavy modules are imported only when an action is chosen, so the menu opens instantly.
def sync_now():
    from synkodilib import app, sync
    app.run_sync(sync.MODE_BOTH)


def receive_only():
    from synkodilib import app, sync
    app.run_sync(sync.MODE_PULL)


def configure():
    from synkodilib import app
    app.addon().openSettings()


def do_pair():
    from synkodilib import pair
    pair.run()


def do_uninstall():
    from synkodilib import uninstall
    uninstall.run()


def status():
    labels = []
    for addon_id, name in ADDONS:
        ok = xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id)
        labels.append('%s  [%s]' % (name, 'OK' if ok else 'MISSING'))
    labels.append('Re-run the initial setup for all')
    sel = xbmcgui.Dialog().select('Add-on status', labels)
    if sel == len(ADDONS):
        from synkodilib.setup import first_run_setup
        first_run_setup(force=True)
    elif 0 <= sel < len(ADDONS):
        addon_id = ADDONS[sel][0]
        if xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
            xbmc.executebuiltin('RunAddon(%s)' % addon_id)
        else:
            xbmc.executebuiltin('InstallAddon(%s)' % addon_id, True)


MENU = [
    ('Sync now (send and receive)', sync_now),
    ('Receive only (new device)', receive_only),
    ('Add-on status / reinstall', status),
    ('Enter GitHub token from phone (QR code)', do_pair),
    ('Configure (GitHub)', configure),
    ('Uninstall Synkodi...', do_uninstall),
]

ACTIONS = {'pair': do_pair, 'uninstall': do_uninstall}
sel = -1
if len(sys.argv) > 1 and sys.argv[1] in ACTIONS:
    MENU = [('', ACTIONS[sys.argv[1]])]
    sel = 0
else:
    sel = xbmcgui.Dialog().select('Synkodi', [m[0] for m in MENU])
if sel >= 0:
    try:
        MENU[sel][1]()
    except Exception:
        import traceback
        xbmc.log('[Synkodi] menu action failed: ' + traceback.format_exc(), xbmc.LOGERROR)
        xbmcgui.Dialog().notification('Synkodi', 'Action failed, see kodi.log', xbmcgui.NOTIFICATION_ERROR, 6000)

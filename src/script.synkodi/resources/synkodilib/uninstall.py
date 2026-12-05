# -*- coding: utf-8 -*-
"""Uninstall Synkodi (and optionally the add-ons it installed).

Safety rules: the Synkodi repository is never removed, and the data of the OTHER add-ons
(Stream4Me library, resume points, ...) is never deleted: a sync would otherwise see the files
as deleted and remove them from GitHub too. Only Synkodi's own data (token, sync state)
can be deleted.
"""
import json
import shutil

import xbmc
import xbmcgui
from xbmcvfs import translatePath as translate

from . import app, vault
from .setup import ADDONS

SELF = 'script.synkodi'


def _disable(addon_id):
    xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'Addons.SetAddonEnabled',
                                    'params': {'addonid': addon_id, 'enabled': False}}))


def _remove_code(addon_id):
    _disable(addon_id)
    shutil.rmtree(translate('special://home/addons/%s' % addon_id), ignore_errors=True)


def run():
    dlg = xbmcgui.Dialog()
    sel = dlg.select('Uninstall Synkodi', [
        'Remove Synkodi only (keep Stream4Me, World Live TV, ...)',
        'Remove Synkodi and the add-ons it installed',
        'Cancel'])
    if sel not in (0, 1):
        return False
    ids = [SELF] + ([a for a, _n in ADDONS] if sel == 1 else [])
    wipe = dlg.yesno('Uninstall Synkodi',
                     'Also delete the saved GitHub token and sync state on this device?\n'
                     '(Your library and the GitHub repository are not touched.)')
    if not dlg.yesno('Uninstall Synkodi', 'Remove %d add-on(s)? Kodi will need a restart.' % len(ids)):
        return False
    for addon_id in ids[1:]:            # others first, Synkodi last: it is the running script
        _remove_code(addon_id)
    if wipe:
        vault.clear(app.addon())
        shutil.rmtree(translate('special://profile/addon_data/%s' % SELF), ignore_errors=True)
    else:
        app.addon().setSetting('setup_done', 'false')
    _remove_code(SELF)
    xbmc.executebuiltin('UpdateLocalAddons')
    dlg.ok('Uninstall Synkodi', 'Done. Please restart Kodi to finish.')
    return True

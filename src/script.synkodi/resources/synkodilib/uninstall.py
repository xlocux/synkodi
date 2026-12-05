# -*- coding: utf-8 -*-
"""Uninstall Synkodi (and optionally the add-ons it installed)."""
import json
import os
import shutil

import xbmc
import xbmcgui
from xbmcvfs import translatePath as translate

from . import app
from .setup import ADDONS

SELF = 'script.synkodi'


def _disable(addon_id):
    xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'Addons.SetAddonEnabled',
                                    'params': {'addonid': addon_id, 'enabled': False}}))


def _remove(addon_id, with_data):
    _disable(addon_id)
    shutil.rmtree(translate('special://home/addons/%s' % addon_id), ignore_errors=True)
    if with_data:
        shutil.rmtree(translate('special://profile/addon_data/%s' % addon_id), ignore_errors=True)


def run():
    dlg = xbmcgui.Dialog()
    sel = dlg.select('Uninstall Synkodi', [
        'Remove Synkodi only (keep Stream4Me, World Live TV, ...)',
        'Remove Synkodi and the add-ons it installed',
        'Cancel'])
    if sel not in (0, 1):
        return False
    ids = [SELF] + ([a for a, _n in ADDONS] if sel == 1 else [])
    data = dlg.yesno('Uninstall Synkodi',
                     'Also delete the saved GitHub token and sync state on this device?\n'
                     '(Your GitHub config repository is not touched.)')
    if not dlg.yesno('Uninstall Synkodi', 'Remove %d add-on(s)? Kodi will need a restart.' % len(ids)):
        return False
    # Others first, Synkodi last: it is the running script and its service
    for addon_id in ids[1:]:
        _remove(addon_id, data)
    app.addon().setSetting('setup_done', 'false')
    _remove(SELF, data)
    xbmc.executebuiltin('UpdateLocalAddons')
    dlg.ok('Uninstall Synkodi', 'Done. Please restart Kodi to finish.')
    return True

# -*- coding: utf-8 -*-
import xbmc
import xbmcaddon
import xbmcgui

ADDONS = [
    ('plugin.video.s4me', 'Stream4Me'),
    ('plugin.video.wltvhelper', 'World Live TV Helper'),
    ('script.ezmaintenanceplus', 'EZ Maintenance+'),
    ('plugin.program.autocompletion', 'AutoCompletion'),
]


def _addon():
    return xbmcaddon.Addon('script.synkodi')


def first_run_setup(force=False):
    addon = _addon()
    if not force and addon.getSettingBool('setup_done'):
        return
    for addon_id, _name in ADDONS:
        if not xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
            xbmc.executebuiltin('InstallAddon(%s)' % addon_id, True)
        # make sure it is enabled
        xbmc.executeJSONRPC('{"jsonrpc":"2.0","method":"Addons.SetAddonEnabled",'
                            '"params":{"addonid":"%s","enabled":true},"id":1}' % addon_id)
    # Stream4Me: on first run it downloads the full add-on and shows its setup
    xbmc.executebuiltin('RunAddon(plugin.video.s4me)', True)
    addon.setSettingBool('setup_done', True)
    xbmcgui.Dialog().notification('Synkodi', 'Installation complete',
                                  addon.getAddonInfo('icon'), 5000)

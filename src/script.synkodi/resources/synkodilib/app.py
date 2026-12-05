# -*- coding: utf-8 -*-
"""Collante tra Kodi e il motore di sync / assistente AI."""
import os
import socket

import xbmc
import xbmcaddon
import xbmcgui

from . import sync
from .github import GitHub, GitHubError
from .kodiglue import Favourites, S4MeViewed, translate

ADDON_ID = 'script.synkodi'
CACERT = 'special://xbmc/system/certs/cacert.pem'


def addon():
    return xbmcaddon.Addon(ADDON_ID)


def log(msg):
    xbmc.log('[Synkodi] %s' % msg, xbmc.LOGINFO)


def notify(msg, ms=5000):
    xbmcgui.Dialog().notification('Synkodi', msg, addon().getAddonInfo('icon'), ms)


def cafile():
    p = translate(CACERT)
    return p if os.path.isfile(p) else None


def configured():
    a = addon()
    return bool(a.getSetting('gh_repo').strip() and a.getSetting('gh_token').strip())


def device_name():
    a = addon()
    return a.getSetting('device_name').strip() or socket.gethostname() or 'firestick'


def run_sync(mode=sync.MODE_BOTH, quiet=False, lite=False):
    """Esegue una sincronizzazione (lite: solo preferiti e visti). Ritorna sync.Result o None."""
    a = addon()
    if not configured():
        if not quiet:
            xbmcgui.Dialog().ok('Synkodi', 'Imposta repository GitHub e token nelle impostazioni '
                                           'di Synkodi (Add-on programmi > Synkodi Installer > Configura).')
            a.openSettings()
        return None
    gh = GitHub(a.getSetting('gh_repo'), a.getSetting('gh_token'),
                a.getSetting('gh_branch') or 'main', cafile=cafile())
    profile = translate('special://profile/')
    state = os.path.join(translate(a.getAddonInfo('profile')), 'state.json')
    virtuals = [Favourites(), S4MeViewed()]
    eng = sync.Engine(gh, profile, state, virtuals, mode=mode, device=device_name(), log=log)
    try:
        res = eng.run(lite=lite)
    except GitHubError as e:
        log('errore GitHub: %s' % e)
        if not quiet:
            notify('Errore GitHub: %s' % e, 8000)
        return None
    except Exception as e:  # rete assente ecc.
        log('errore sync: %s' % e)
        if not quiet:
            notify('Sync fallita: %s' % e, 8000)
        return None
    log('sync%s: %s' % (' leggera' if lite else '', res))
    files = [p for p in res.pulled if p.startswith(sync.PREFIX)]
    if any('/videolibrary/' in p or '/library/' in p for p in files) and a.getSettingBool('update_library'):
        xbmc.executebuiltin('UpdateLibrary(video)')
    if lite:
        return res
    if not quiet or res.pulled or res.pushed:
        msg = str(res)
        if files:
            msg += ' - riavvia Kodi per applicare le impostazioni'
        notify(msg)
    return res

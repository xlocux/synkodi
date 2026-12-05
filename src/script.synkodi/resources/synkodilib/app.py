# -*- coding: utf-8 -*-
"""Glue between Kodi and the sync engine."""
import os
import socket
import time

import xbmc
import xbmcaddon
import xbmcgui

from . import sync, vault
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


def token():
    return vault.load(addon())


def configured():
    return bool(addon().getSetting('gh_repo').strip() and token())


def device_name():
    a = addon()
    return a.getSetting('device_name').strip() or socket.gethostname() or 'firestick'


_last_refused = [0]


def _notify_refused(msg):
    # the service retries every few minutes: tell the user at most once an hour
    if time.time() - _last_refused[0] > 3600:
        _last_refused[0] = time.time()
        notify('Sync stopped: ' + msg, 15000)


def run_sync(mode=sync.MODE_BOTH, quiet=False, lite=False):
    """Run a sync (lite: favourites and watched state only). Returns sync.Result or None."""
    a = addon()
    if not configured():
        if not quiet:
            xbmcgui.Dialog().ok('Synkodi', 'Set the GitHub repository and token in the Synkodi settings '
                                           '(Program add-ons > Synkodi > Configure).')
            a.openSettings()
        return None
    try:
        gh = GitHub(a.getSetting('gh_repo'), token(), a.getSetting('gh_branch') or 'main', cafile=cafile())
    except GitHubError as e:
        log('settings error: %s' % e)
        if not quiet:
            notify('Check the settings: %s' % e, 8000)
        return None
    profile = translate('special://profile/')
    state = os.path.join(translate(a.getAddonInfo('profile')), 'state.json')
    virtuals = [Favourites(), S4MeViewed()]
    eng = sync.Engine(gh, profile, state, virtuals, mode=mode, device=device_name(), log=log)
    try:
        res = eng.run(lite=lite)
    except sync.Refused as e:
        log('REFUSED: %s' % e)
        _notify_refused(str(e))
        return None
    except GitHubError as e:
        log('GitHub error: %s' % e)
        if not quiet:
            notify('GitHub error: %s' % e, 8000)
        return None
    except Exception as e:  # network down, etc.
        log('sync error: %s' % e)
        if not quiet:
            notify('Sync failed: %s' % e, 8000)
        return None
    log('%ssync: %s' % ('light ' if lite else '', res))
    files = [p for p in res.pulled if p.startswith(sync.PREFIX)]
    if any('/videolibrary/' in p or '/library/' in p for p in files) and a.getSettingBool('update_library'):
        xbmc.executebuiltin('UpdateLibrary(video)')
    if lite:
        return res
    if not quiet or res.pulled or res.pushed:
        msg = str(res)
        if files:
            msg += ' - restart Kodi to apply the settings'
        notify(msg)
    return res

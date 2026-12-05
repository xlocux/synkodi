# -*- coding: utf-8 -*-
"""Where the GitHub token lives.

Kodi keeps add-on settings in /sdcard/Android/data/..., which other apps and adb can read.
So the token is kept in the app-private folder (/data/user/0/<package>/files) when Kodi can
write there; the setting only holds a marker. If there is no private folder (non-Android),
the token stays in the setting. The token is never part of what gets synced.
"""
import os

import xbmcvfs

MARK = '(stored privately)'
SETTING = 'gh_token'
FILE = 'synkodi-token'


def _private_dir():
    # special://xbmc/ is <app-private>/cache/apk/assets on Android
    base = xbmcvfs.translatePath('special://xbmc/').rstrip('/')
    root = os.path.dirname(os.path.dirname(os.path.dirname(base)))
    d = os.path.join(root, 'files')
    if root.startswith('/data/') and os.path.isdir(d) and os.access(d, os.W_OK):
        return d
    return None


def _write(path, text):
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(text)
    os.replace(tmp, path)


def save(addon, token):
    """Store the token; returns True if it is in the private folder."""
    token = token.strip()
    d = _private_dir()
    if d and token:
        try:
            _write(os.path.join(d, FILE), token)
            addon.setSetting(SETTING, MARK)
            return True
        except OSError:
            pass
    addon.setSetting(SETTING, token)
    return False


def load(addon):
    """The token ('' if none). A token typed into the settings is moved to the private folder."""
    value = addon.getSetting(SETTING).strip()
    if value == MARK:
        d = _private_dir()
        try:
            with open(os.path.join(d, FILE)) as f:
                return f.read().strip()
        except (OSError, TypeError):
            return ''
    if value:
        save(addon, value)
    return value


def clear(addon):
    d = _private_dir()
    if d:
        try:
            os.remove(os.path.join(d, FILE))
        except OSError:
            pass
    addon.setSetting(SETTING, '')

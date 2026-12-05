# -*- coding: utf-8 -*-
"""Optional clean-up: Kodi's temp folder and the downloaded add-on packages.

Library, settings and installed add-ons are not touched. The logs are kept, and so is the
`scrapers/<id>` folders (their content is cache, but the scrapers need the folders themselves).
"""
import os
import shutil

import xbmcgui
from xbmcvfs import translatePath as translate

FOLDERS = ['special://temp/', 'special://home/addons/packages/', 'special://home/addons/temp/']
KEEP = ('kodi.log', 'kodi.old.log')


def _size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(b, n)) for b, _d, names in os.walk(path) for n in names
               if os.path.isfile(os.path.join(b, n)))


def wipe(folder):
    """Delete what is inside folder; returns the bytes freed."""
    freed = 0
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    for name in names:
        path = os.path.join(folder, name)
        if name in KEEP:
            continue
        if name == 'scrapers':      # empty each scraper's cache, keep the folders
            freed += sum(wipe(os.path.join(path, sub)) for sub in os.listdir(path))
            continue
        try:
            freed += _size(path)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        except OSError:
            pass
    return freed


def run():
    dlg = xbmcgui.Dialog()
    if not dlg.yesno('Synkodi', 'Delete cache, temporary files and downloaded add-on packages?\n'
                                '(Library, settings and add-ons are not touched.)'):
        return False
    freed = sum(wipe(translate(f)) for f in FOLDERS)
    dlg.ok('Synkodi', 'Done: %.1f MB freed.' % (freed / 1048576.0))
    return True

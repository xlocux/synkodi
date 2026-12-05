# -*- coding: utf-8 -*-
"""The last few things that started playing from a plug-in or a .strm file (title, address), so the
phone remote can resume them. One tiny file, rewritten only when something new starts."""
import json
import os

import xbmc
from xbmcvfs import translatePath as translate

KEEP = 6
FILE = 'special://profile/addon_data/script.synkodi/lastplayed.json'


def recent():
    try:
        with open(translate(FILE), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def record():
    """Call when playback has started."""
    path = xbmc.getInfoLabel('Player.Filenameandpath')
    if not (path.startswith('plugin://') or path.endswith('.strm')) or 'synkodi' in path:
        return
    info = xbmc.getInfoLabel
    show, se, ep = info('VideoPlayer.TVShowTitle'), info('VideoPlayer.Season'), info('VideoPlayer.Episode')
    label = ('%s %sx%02d' % (show, se, int(ep))) if show and se.isdigit() and ep.isdigit() else (
        info('VideoPlayer.Title') or info('Player.Title'))
    items = recent()
    if items and items[0]['id'] == path:
        return
    items = [{'id': path, 'label': label or 'Video'}] + [i for i in items if i['id'] != path and i['label'] != label]
    folder = os.path.dirname(translate(FILE))
    os.makedirs(folder, exist_ok=True)
    with open(translate(FILE), 'w', encoding='utf-8') as f:
        json.dump(items[:KEEP], f)

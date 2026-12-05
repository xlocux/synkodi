# -*- coding: utf-8 -*-
"""Synkodi: sincronizzazione config/preferiti/serie via GitHub, assistente AI, stato addon."""
import os
import sys

import xbmc
import xbmcgui

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))

from synkodilib import app, sync  # noqa: E402
from synkodilib.setup import ADDONS, first_run_setup  # noqa: E402


def ai_chat():
    from synkodilib import ai
    from synkodilib.kodiglue import Favourites, translate
    a = app.addon()
    try:
        favs = Favourites().read()
    except Exception:
        favs = []
    titles = []
    for rel in ('Film', 'Serie TV'):
        for base in ('addon_data/plugin.video.s4me/videolibrary/', 'addon_data/plugin.video.s4me/library/'):
            d = translate('special://profile/' + base + rel)
            if os.path.isdir(d):
                titles += [n.split(' [')[0] for n in sorted(os.listdir(d))]
    chat = ai.Chat(a.getSetting('ai_url') or 'https://api.deepseek.com', a.getSetting('ai_key'),
                   a.getSetting('ai_model') or 'deepseek-chat', cafile=app.cafile(),
                   context=ai.build_context(favs, titles))
    dlg = xbmcgui.Dialog()
    question = ''
    while True:
        question = dlg.input('Chiedi all\'AI (annulla per uscire)', defaultt='')
        if not question:
            return
        prog = xbmcgui.DialogProgress()
        prog.create('Synkodi AI', 'Sto pensando...')
        try:
            answer = chat.ask(question)
        except ai.AIError as e:
            answer = 'Errore: %s' % e
        finally:
            prog.close()
        dlg.textviewer('Synkodi AI', answer)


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
    ('Assistente AI', ai_chat),
    ('Stato addon / reinstalla', status),
    ('Configura (GitHub, AI)', lambda: app.addon().openSettings()),
]

sel = xbmcgui.Dialog().select('Synkodi', [m[0] for m in MENU])
if sel >= 0:
    MENU[sel][1]()

# -*- coding: utf-8 -*-
"""Parte che parla con Kodi: preferiti (JSON-RPC) e "visti" di Stream4Me (sqlite)."""
import json
import os
import pickle
import sqlite3

import xbmc
import xbmcvfs

from .sync import Virtual, fav_key, merge_dict, merge_list

S4ME_DB = 'special://profile/addon_data/plugin.video.s4me/db.sqlite'


def rpc(method, params=None):
    req = {'jsonrpc': '2.0', 'id': 1, 'method': method}
    if params:
        req['params'] = params
    resp = json.loads(xbmc.executeJSONRPC(json.dumps(req)))
    if 'error' in resp:
        raise RuntimeError('%s: %s' % (method, resp['error'].get('message')))
    return resp.get('result', {})


def translate(path):
    return xbmcvfs.translatePath(path)


class Favourites(Virtual):
    name = 'favourites'
    path = 'favourites.json'
    PROPS = ['window', 'windowparameter', 'thumbnail', 'path']

    def empty(self):
        return []

    def read(self):
        res = rpc('Favourites.GetFavourites', {'properties': self.PROPS})
        out = []
        for f in res.get('favourites') or []:
            if f.get('type') == 'unknown':
                continue
            out.append(dict((k, v) for k, v in f.items() if v not in (None, '')))
        # ordine canonico, altrimenti due Firestick si rimandano la lista in loop
        return sorted(out, key=fav_key)

    def merge(self, base, local, remote):
        return sorted(merge_list(base, local, remote, fav_key), key=fav_key)

    def _params(self, f):
        p = {'title': f.get('title', ''), 'type': f['type']}
        for k in ('path', 'window', 'windowparameter', 'thumbnail'):
            if f.get(k):
                p[k] = f[k]
        return p

    def apply(self, target):
        # AddFavourite e' un interruttore: aggiunge se manca, rimuove se esiste
        cur = dict((fav_key(f), f) for f in self.read())
        want = dict((fav_key(f), f) for f in target)
        for k, f in cur.items():
            if k not in want:
                rpc('Favourites.AddFavourite', self._params(f))
        for k, f in want.items():
            if k not in cur:
                rpc('Favourites.AddFavourite', self._params(f))


class S4MeViewed(Virtual):
    """Tabella 'viewed' di Stream4Me: tmdb_id -> secondi (film) o {"SxE": secondi} (serie)."""
    name = 's4me_viewed'
    path = 's4me/viewed.json'

    def empty(self):
        return {}

    def _db(self):
        p = translate(S4ME_DB)
        if not os.path.isfile(p):
            raise RuntimeError('Stream4Me non ancora avviato (db.sqlite assente)')
        return sqlite3.connect(p, timeout=15)

    def read(self):
        con = self._db()
        try:
            rows = con.execute('SELECT key, value FROM viewed').fetchall()
        finally:
            con.close()
        out = {}
        for k, v in rows:
            try:
                out[str(k)] = pickle.loads(bytes(v))
            except Exception:
                continue
        return out

    def merge(self, base, local, remote):
        return merge_dict(base, local, remote)

    def apply(self, target):
        con = self._db()
        try:
            have = set(r[0] for r in con.execute('SELECT key FROM viewed'))
            for k, v in target.items():
                blob = sqlite3.Binary(pickle.dumps(v, protocol=pickle.HIGHEST_PROTOCOL))
                con.execute('REPLACE INTO viewed (key, value) VALUES (?, ?)', (k, blob))
            for k in have - set(target):
                con.execute('DELETE FROM viewed WHERE key = ?', (k,))
            con.commit()
        finally:
            con.close()

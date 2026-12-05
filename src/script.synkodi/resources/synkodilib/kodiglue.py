# -*- coding: utf-8 -*-
"""The part that talks to Kodi: favourites (JSON-RPC) and Stream4Me "viewed" (sqlite)."""
import io
import json
import os
import pickle
import sqlite3

import xbmc
import xbmcvfs

from .sync import Virtual, fav_key, merge_dict, merge_list

S4ME_DB = 'special://profile/addon_data/plugin.video.s4me/db.sqlite'


class _PlainUnpickler(pickle.Unpickler):
    """Only plain data (numbers, strings, lists, dicts): a pickle that names any class or
    function is refused, so a tampered database cannot run code inside Kodi."""

    def find_class(self, module, name):
        raise pickle.UnpicklingError('%s.%s is not allowed' % (module, name))


def plain_loads(blob):
    return _PlainUnpickler(io.BytesIO(blob)).load()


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
            if f.get('type') in (None, 'unknown'):
                continue
            out.append(dict((k, v) for k, v in f.items() if v not in (None, '')))
        # canonical order, otherwise two devices keep sending the list back and forth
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
        # AddFavourite is a toggle: adds if missing, removes if present
        cur = dict((fav_key(f), f) for f in self.read())
        want = dict((fav_key(f), f) for f in target if f.get('type'))
        for k, f in cur.items():
            if k not in want:
                rpc('Favourites.AddFavourite', self._params(f))
        for k, f in want.items():
            if k not in cur:
                rpc('Favourites.AddFavourite', self._params(f))


class S4MeViewed(Virtual):
    """Stream4Me 'viewed' table: tmdb_id -> seconds (movies) or {"SxE": seconds} (series)."""
    name = 's4me_viewed'
    path = 's4me/viewed.json'
    _rows = {}

    def empty(self):
        return {}

    def _db(self):
        p = translate(S4ME_DB)
        if not os.path.isfile(p):
            raise RuntimeError('Stream4Me has not been started yet (db.sqlite missing)')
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
                out[str(k)] = plain_loads(bytes(v))
            except Exception:
                continue
        self._rows = out           # apply() touches only what changed since this read, nothing newer
        return out

    def merge(self, base, local, remote):
        return merge_dict(base, local, remote)

    def apply(self, target):
        con = self._db()
        try:
            for k, v in target.items():
                if self._rows.get(k, self) == v:
                    continue
                blob = sqlite3.Binary(pickle.dumps(v, protocol=pickle.HIGHEST_PROTOCOL))
                con.execute('REPLACE INTO viewed (key, value) VALUES (?, ?)', (k, blob))
            for k in set(self._rows) - set(target):
                con.execute('DELETE FROM viewed WHERE key = ?', (k,))
            con.commit()
        finally:
            con.close()

# -*- coding: utf-8 -*-
"""Motore di sincronizzazione Synkodi (indipendente da Kodi, testabile sul PC).

Repo di config (privato) su GitHub:
    synkodi.json          manifest: cosa sincronizzare (include/exclude)
    favourites.json       preferiti di Kodi                 (file virtuale)
    s4me/viewed.json      visti / punti di ripresa S4Me     (file virtuale)
    profile/<percorso>    file sotto special://profile/, es.
                          profile/addon_data/plugin.video.s4me/videolibrary/Serie TV/...

Per ogni file confronta tre versioni: base (ultima sincronizzata da questa
Firestick), locale e remota:
    solo remoto cambiato  -> scarica
    solo locale cambiato  -> carica (un solo commit per tutta la sincronizzazione)
    entrambi cambiati     -> file virtuali: merge a 3 vie
                             altri file: vince il remoto, la copia locale va in
                             addon_data/script.synkodi/conflicts/
"""
import hashlib
import json
import os
import re
import time

from .github import EmptyRepo, GitHubError

MANIFEST = 'synkodi.json'
PREFIX = 'profile/'

DEFAULT_MANIFEST = {
    'include': [
        # file virtuali (vedi VIRTUAL in kodiglue.py)
        'favourites',
        's4me_viewed',
        # file reali sotto special://profile/
        'sources.xml',
        'addon_data/plugin.video.s4me/**',
        'addon_data/plugin.video.wltvhelper/**',
    ],
    'exclude': [
        '**/cache/**', '**/.cache/**', '**/temp/**', '**/tmp/**',
        '**/*.log', '**/*.pyc', '**/*.sqlite', '**/*.sqlite-*', '**/*.db', '**/*.db-*',
        '**/cookies*', '**/*cookie*.dat',
        'addon_data/plugin.video.s4me/downloads/**',
    ],
    'max_file_kb': 1024,
}
# mai sincronizzati: contengono il token
NEVER = ['addon_data/script.synkodi/**']

MODE_BOTH = 0
MODE_PULL = 1


def git_sha(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def glob_re(pattern):
    """glob con ** (anche zero cartelle), * e ? che non attraversano '/'."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out.append('(?:.*/)?')
            i += 3
        elif pattern.startswith('**', i):
            out.append('.*')
            i += 2
        elif pattern[i] == '*':
            out.append('[^/]*')
            i += 1
        elif pattern[i] == '?':
            out.append('[^/]')
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile(''.join(out) + r'\Z')


def dump_json(obj):
    return (json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode('utf-8')


def load_json(data, default):
    return json.loads(data.decode('utf-8')) if data else default


class Selector(object):
    def __init__(self, manifest, virtual_names):
        inc = manifest.get('include', [])
        self.virtual = [n for n in inc if n in virtual_names]
        files = [p for p in inc if p not in virtual_names]
        self.include = [(p, glob_re(p)) for p in files]
        self.exclude = [glob_re(p) for p in list(manifest.get('exclude', [])) + NEVER]
        self.max_bytes = int(manifest.get('max_file_kb', 1024)) * 1024

    def match(self, rel):
        return (any(r.match(rel) for _p, r in self.include)
                and not any(r.match(rel) for r in self.exclude))

    def roots(self):
        """cartelle da scandire: la parte fissa di ogni pattern."""
        for pat, _r in self.include:
            fixed = []
            for part in pat.split('/'):
                if any(c in part for c in '*?['):
                    break
                fixed.append(part)
            yield '/'.join(fixed)


# -- file virtuali -----------------------------------------------------------

class Virtual(object):
    """Dato che non e' un file: read() -> oggetto json, apply(oggetto), merge a 3 vie."""
    name = None       # nome usato nel manifest
    path = None       # percorso nel repo

    def read(self):
        raise NotImplementedError

    def apply(self, obj):
        raise NotImplementedError

    def merge(self, base, local, remote):
        raise NotImplementedError

    def empty(self):
        return None


def fav_key(f):
    return (f.get('type', ''), f.get('title', ''), f.get('path', ''),
            f.get('window', ''), f.get('windowparameter', ''))


def merge_list(base, local, remote, key):
    """liste: tiene le aggiunte di entrambi, applica le rimozioni di entrambi."""
    bk = set(key(f) for f in base)
    lk = set(key(f) for f in local)
    rk = set(key(f) for f in remote)
    removed = (bk - lk) | (bk - rk)
    out, seen = [], set()
    for f in remote + local:
        k = key(f)
        if k in seen or k in removed:
            continue
        seen.add(k)
        out.append(f)
    return out


_MISSING = object()


def merge_dict(base, local, remote):
    """dict (anche annidati): per ogni chiave vince chi l'ha cambiata; se tutti e due, il locale."""
    out = {}
    for k in set(base) | set(local) | set(remote):
        b, l, r = base.get(k, _MISSING), local.get(k, _MISSING), remote.get(k, _MISSING)
        if isinstance(l, dict) and isinstance(r, dict):
            v = merge_dict(b if isinstance(b, dict) else {}, l, r)
        elif l == r:
            v = l
        elif l == b:
            v = r
        elif r == b:
            v = l
        elif (isinstance(l, (int, float)) and isinstance(r, (int, float))
              and not isinstance(l, bool)):
            v = max(l, r)   # punti di ripresa: vale la visione piu' avanzata
        else:
            v = l
        if v is not _MISSING:
            out[k] = v
    return out


# -- motore ----------------------------------------------------------------

class Result(object):
    def __init__(self):
        self.pulled = []
        self.pushed = []
        self.deleted_local = []
        self.conflicts = []
        self.skipped = []

    def __str__(self):
        return 'ricevuti %d, inviati %d, conflitti %d' % (
            len(self.pulled), len(self.pushed), len(self.conflicts))


class Engine(object):
    """
    gh          client GitHub (github.GitHub)
    root        cartella locale corrispondente a special://profile/
    state_path  file json con lo stato dell'ultima sincronizzazione
    virtuals    lista di oggetti Virtual disponibili su questa Firestick
    """

    def __init__(self, gh, root, state_path, virtuals=(), mode=MODE_BOTH,
                 device='firestick', backup_dir=None, log=None):
        self.gh = gh
        self.root = root
        self.state_path = state_path
        self.virtuals = dict((v.name, v) for v in virtuals)
        self.mode = mode
        self.device = device
        self.backup_dir = backup_dir or os.path.join(os.path.dirname(state_path), 'conflicts')
        self.log = log or (lambda msg: None)

    # -- stato --
    def _load_state(self):
        try:
            with open(self.state_path, 'r') as f:
                s = json.load(f)
        except (IOError, OSError, ValueError):
            s = {}
        s.setdefault('files', {})   # percorso -> sha git dell'ultima versione sincronizzata
        s.setdefault('vbase', {})   # percorso virtuale -> contenuto dell'ultima versione sincronizzata
        return s

    def _save_state(self, s):
        _atomic_write(self.state_path, json.dumps(s, indent=1, sort_keys=True).encode('utf-8'))

    # -- locale --
    def _scan(self, sel):
        out = {}
        for top in set(sel.roots()):
            start = os.path.join(self.root, *top.split('/')) if top else self.root
            if os.path.isfile(start):
                self._add(out, sel, top, start)
                continue
            for base, dirs, names in os.walk(start):
                dirs.sort()
                for n in names:
                    if n.endswith('.synkodi-tmp'):
                        continue
                    full = os.path.join(base, n)
                    rel = os.path.relpath(full, self.root).replace(os.sep, '/')
                    self._add(out, sel, rel, full)
        return out

    def _add(self, out, sel, rel, full):
        if not sel.match(rel):
            return
        if os.path.getsize(full) > sel.max_bytes:
            self.log('salto %s: troppo grande' % rel)
            return
        with open(full, 'rb') as f:
            out[PREFIX + rel] = f.read()

    def _local_path(self, path):
        return os.path.join(self.root, *path[len(PREFIX):].split('/'))

    def _backup(self, path, data):
        dest = os.path.join(self.backup_dir, time.strftime('%Y%m%d-%H%M%S'), *path.split('/'))
        _atomic_write(dest, data)

    # -- sincronizzazione --
    def run(self, lite=False):
        """lite=True: solo i file virtuali (preferiti, visti/punti di ripresa); niente scansione
        dei file, quindi e' veloce e si puo' lanciare spesso."""
        for attempt in range(3):
            try:
                return self._run_once(lite)
            except GitHubError as e:
                # 422 = un'altra Firestick ha fatto push nel frattempo: si riparte
                if e.status != 422 or attempt == 2:
                    raise
                self.log('push concorrente, riprovo')

    def _run_once(self, lite=False):
        res = Result()
        try:
            head = self.gh.head()
        except EmptyRepo:
            self.gh.init_empty(MANIFEST, dump_json(DEFAULT_MANIFEST),
                               'synkodi: manifest iniziale (%s)' % self.device)
            head = self.gh.head()
        remote, tree_sha = self.gh.tree(head)

        manifest = DEFAULT_MANIFEST
        if MANIFEST in remote:
            try:
                manifest = json.loads(self.gh.blob(remote[MANIFEST]).decode('utf-8'))
            except ValueError:
                self.log('synkodi.json non valido: uso il manifest predefinito')
        sel = Selector(manifest, self.virtuals)

        state = self._load_state()
        local = {} if lite else self._scan(sel)

        # file virtuali attivi: percorso -> (Virtual, contenuto locale)
        active = {}
        for name in sel.virtual:
            v = self.virtuals[name]
            try:
                obj = v.read()
            except Exception as e:  # es. S4Me non ancora installato
                self.log('salto %s: %s' % (name, e))
                continue
            active[v.path] = (v, obj)
            local[v.path] = dump_json(obj)

        remote_sel = dict((p, s) for p, s in remote.items()
                          if p in active or (not lite and p.startswith(PREFIX) and sel.match(p[len(PREFIX):])))

        # tanti file da scaricare (prima sincronizzazione): un solo zip invece di un GET per file
        need = {}
        for path, r_sha in remote_sel.items():
            if r_sha != state['files'].get(path) and (path not in local or git_sha(local[path]) != r_sha):
                need[path] = r_sha
        if hasattr(self.gh, 'prefetch'):
            self.gh.prefetch(need)

        push = {}
        for path in sorted(set(local) | set(remote_sel)):
            data = local.get(path)
            l_sha = git_sha(data) if data is not None else None
            r_sha = remote_sel.get(path)
            b_sha = state['files'].get(path)

            if l_sha == r_sha:
                self._mark(state, path, l_sha, data)
            elif l_sha == b_sha:
                self._take_remote(path, r_sha, data, state, active, res)
            elif r_sha == b_sha:
                if self.mode == MODE_PULL:
                    res.skipped.append(path)
                elif data is not None or r_sha is not None:
                    push[path] = data
            else:
                res.conflicts.append(path)
                if path in active:
                    v, l_obj = active[path]
                    r_obj = load_json(self.gh.blob(r_sha), v.empty()) if r_sha else v.empty()
                    b_obj = state['vbase'].get(path, v.empty())
                    merged = v.merge(b_obj, l_obj, r_obj)
                    if merged != l_obj:
                        v.apply(merged)
                        res.pulled.append(path)
                    blob = dump_json(merged)
                    if git_sha(blob) != r_sha and self.mode == MODE_BOTH:
                        push[path] = blob
                    else:
                        self._mark(state, path, r_sha, blob)
                else:
                    if data is not None:
                        self._backup(path, data)
                    self._take_remote(path, r_sha, data, state, active, res)
            self._save_state(state)

        if push:
            names = ', '.join(sorted(set(p.rsplit('/', 1)[-1] for p in push))[:5])
            self.gh.commit(head, tree_sha, push, 'synkodi: %s aggiorna %s%s' % (
                self.device, names, ' (+%d)' % (len(push) - 5) if len(push) > 5 else ''))
            for path, data in push.items():
                self._mark(state, path, git_sha(data) if data is not None else None, data)
                res.pushed.append(path)
            self._save_state(state)
        return res

    def _mark(self, state, path, sha, data=None):
        if sha is None:
            state['files'].pop(path, None)
            state['vbase'].pop(path, None)
            return
        state['files'][path] = sha
        if not path.startswith(PREFIX) and data is not None:
            state['vbase'][path] = load_json(data, None)

    def _take_remote(self, path, r_sha, local_data, state, active, res):
        if path in active:
            v = active[path][0]
            blob = self.gh.blob(r_sha) if r_sha else None
            v.apply(load_json(blob, v.empty()) if blob else v.empty())
            self._mark(state, path, r_sha, blob)
        elif r_sha is None:
            if local_data is not None:
                os.remove(self._local_path(path))
                res.deleted_local.append(path)
            self._mark(state, path, None)
            return
        else:
            _atomic_write(self._local_path(path), self.gh.blob(r_sha))
            self._mark(state, path, r_sha)
        res.pulled.append(path)


def _atomic_write(path, data):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    tmp = path + '.synkodi-tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)

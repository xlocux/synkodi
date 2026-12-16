# -*- coding: utf-8 -*-
"""Synkodi sync engine (independent from Kodi, testable on a PC).

Config repo (private) on GitHub:
    synkodi.json          manifest: what to sync (include/exclude)
    favourites.json       Kodi favourites                   (virtual file)
    s4me/viewed.json      Stream4Me watched / resume points (virtual file)
    profile/<path>        files under special://profile/, e.g.
                          profile/addon_data/plugin.video.s4me/videolibrary/Serie TV/...

For every file it compares three versions: base (last one synced by this
device), local and remote:
    only remote changed   -> download
    only local changed    -> upload (a single commit for the whole sync)
    both changed          -> virtual files: three-way merge
                             other files: remote wins, the local copy is saved in
                             addon_data/script.synkodi/conflicts/
"""
import hashlib
import json
import os
import re
import shutil
import time

from .github import EmptyRepo, GitHubError

MANIFEST = 'synkodi.json'
PREFIX = 'profile/'

DEFAULT_MANIFEST = {
    'include': [
        # virtual files (see kodiglue.py)
        'favourites',
        's4me_viewed',
        # real files under special://profile/
        'sources.xml',
        'addon_data/plugin.video.s4me/**',
        'addon_data/plugin.video.wltvhelper/**',
        # Kodi menus: skin settings and custom menu entries (not guisettings.xml: it holds per-TV audio/video settings)
        'addon_data/skin.*/**',
        'addon_data/script.skinshortcuts/**',
    ],
    'exclude': [
        '**/cache/**', '**/.cache/**', '**/temp/**', '**/tmp/**',
        '**/*.log', '**/*.pyc', '**/*.sqlite', '**/*.sqlite-*', '**/*.db', '**/*.db-*',
        '**/cookies*', '**/*cookie*.dat',
        'addon_data/plugin.video.s4me/downloads/**',
    ],
    'max_file_kb': 1024,
}
# never synced: they contain the token
NEVER = [
    'addon_data/script.synkodi/**',
    # whatever the (remote) manifest says, these are never uploaded or overwritten
    'passwords.xml', 'profiles.xml', 'advancedsettings.xml', 'keymaps/**', 'sources.xml.bak',
    '**/*.pem', '**/*.key', '**/*.p12',
]
# the local ceiling: whatever the (remote) manifest includes, only these are ever written
ALLOWED = ['sources.xml', 'addon_data/plugin.video.s4me/**', 'addon_data/plugin.video.wltvhelper/**',
           'addon_data/skin.*/**', 'addon_data/script.skinshortcuts/**']
KEEP_BACKUPS_DAYS = 30
MAX_DELETES = 50    # more deletions than this in one sync are refused (see Refused)

MODE_BOTH = 0
MODE_PULL = 1


class Refused(Exception):
    """The sync was stopped on purpose: it would have deleted too many files."""


def safe_rel(rel):
    """True if rel is a plain relative path with no '..', empty parts, drive letters or NUL."""
    if not rel or '\\' in rel or '\0' in rel or rel.startswith('/'):
        return False
    return all(p not in ('', '.', '..') and ':' not in p for p in rel.split('/'))


def git_sha(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def glob_re(pattern):
    """glob with ** (also zero folders); * and ? do not cross '/'."""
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
        self.allowed = [glob_re(p) for p in ALLOWED]
        self.max_bytes = int(manifest.get('max_file_kb', 1024)) * 1024

    def match(self, rel):
        return (safe_rel(rel)
                and any(r.match(rel) for r in self.allowed)
                and any(r.match(rel) for _p, r in self.include)
                and not any(r.match(rel) for r in self.exclude))

    def roots(self):
        """folders to scan: the fixed part of every pattern."""
        for pat, _r in self.include:
            fixed = []
            for part in pat.split('/'):
                if any(c in part for c in '*?['):
                    break
                fixed.append(part)
            yield '/'.join(fixed)


# -- virtual files -----------------------------------------------------------

class Virtual(object):
    """Data that is not a file: read() -> json object, apply(object), three-way merge."""
    name = None       # name used in the manifest
    path = None       # path in the repo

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
    """lists: keep the additions of both sides, apply the removals of both sides."""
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
    """dicts (also nested): for each key the side that changed it wins; if both did, local wins."""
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
            v = max(l, r)   # resume points: the furthest position wins
        else:
            v = l
        if v is not _MISSING:
            out[k] = v
    return out


# -- engine ----------------------------------------------------------------

class Result(object):
    def __init__(self):
        self.pulled = []
        self.pushed = []
        self.deleted_local = []
        self.conflicts = []
        self.skipped = []

    def __str__(self):
        return 'received %d, sent %d, conflicts %d' % (
            len(self.pulled), len(self.pushed), len(self.conflicts))


class Engine(object):
    """
    gh          client GitHub (github.GitHub)
    root        local folder matching special://profile/
    state_path  json file holding the state of the last sync
    virtuals    list of Virtual objects available on this device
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

    # -- state --
    def _load_state(self):
        try:
            with open(self.state_path, 'r') as f:
                s = json.load(f)
        except (IOError, OSError, ValueError):
            s = {}
        s.setdefault('files', {})   # path -> git sha of the last synced version
        s.setdefault('vbase', {})   # virtual path -> content of the last synced version
        return s

    def _save_state(self, s):
        _atomic_write(self.state_path, json.dumps(s, separators=(',', ':')).encode('utf-8'))

    # -- local --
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
            self.log('skipping %s: too large' % rel)
            return
        with open(full, 'rb') as f:
            out[PREFIX + rel] = git_sha(f.read())      # only the hash is kept in memory

    def _local_path(self, path):
        return os.path.join(self.root, *path[len(PREFIX):].split('/'))

    def _backup(self, path, data):
        dest = os.path.join(self.backup_dir, time.strftime('%Y%m%d-%H%M%S'), *path.split('/'))
        _atomic_write(dest, data)
        old = time.strftime('%Y%m%d-%H%M%S', time.localtime(time.time() - KEEP_BACKUPS_DAYS * 86400))
        for d in os.listdir(self.backup_dir):
            if d < old:
                shutil.rmtree(os.path.join(self.backup_dir, d), ignore_errors=True)

    def _read(self, path, virtual):
        """content of a local file (None if it is gone), read only when it is needed."""
        if path in virtual:
            return virtual[path]
        try:
            with open(self._local_path(path), 'rb') as f:
                return f.read()
        except (IOError, OSError):
            return None

    # -- synchronisation --
    def run(self, lite=False):
        """lite=True: only the virtual files (favourites, watched/resume points); no file scan,
        so it is fast and can run often."""
        for attempt in range(3):
            try:
                return self._run_once(lite)
            except GitHubError as e:
                # 422 = another device pushed in the meantime: start over
                if e.status != 422 or attempt == 2:
                    raise
                self.log('concurrent push, retrying')

    def _virtuals_unchanged(self, state):
        """True if every virtual file still equals what the last sync stored."""
        for v in self.virtuals.values():
            try:
                sha = git_sha(dump_json(v.read()))
            except Exception:
                continue
            if sha != state['files'].get(v.path):
                return False
        return True

    def _run_once(self, lite=False):
        res = Result()
        try:
            head = self.gh.head()
        except EmptyRepo:
            self.gh.init_empty(MANIFEST, dump_json(DEFAULT_MANIFEST),
                               'synkodi: initial manifest (%s)' % self.device)
            head = self.gh.head()
        state = self._load_state()
        # light sync, nothing new on GitHub and nothing changed here: skip the whole tree download
        if lite and head == state.get('head') and self._virtuals_unchanged(state):
            return res
        remote, tree_sha = self.gh.tree(head)

        manifest = DEFAULT_MANIFEST
        if MANIFEST in remote:
            try:
                manifest = json.loads(self.gh.blob(remote[MANIFEST]).decode('utf-8'))
            except ValueError:
                self.log('invalid synkodi.json: using the default manifest')
        sel = Selector(manifest, self.virtuals)

        local = {} if lite else self._scan(sel)       # path -> git sha (files are read only when needed)

        # active virtual files: path -> (Virtual, local object); virtual: path -> local content
        active, virtual = {}, {}
        for name in sel.virtual:
            v = self.virtuals[name]
            try:
                obj = v.read()
            except Exception as e:  # e.g. Stream4Me not installed yet
                self.log('skipping %s: %s' % (name, e))
                continue
            active[v.path] = (v, obj)
            virtual[v.path] = dump_json(obj)
            local[v.path] = git_sha(virtual[v.path])

        remote_sel = dict((p, s) for p, s in remote.items()
                          if p in active or (not lite and p.startswith(PREFIX) and sel.match(p[len(PREFIX):])))
        del remote

        # many files to download (first sync): one zip instead of one GET per file
        need = dict((p, r) for p, r in remote_sel.items()
                    if r != state['files'].get(p) and local.get(p) != r)
        if hasattr(self.gh, 'prefetch'):
            self.gh.prefetch(need)
        del need

        self._check_deletions(local, remote_sel, state, manifest)

        push = {}
        for path in sorted(set(local) | set(remote_sel)):
            l_sha, r_sha, b_sha = local.get(path), remote_sel.get(path), state['files'].get(path)

            if l_sha == r_sha:
                self._mark(state, path, l_sha, virtual.get(path))
            elif l_sha == b_sha:
                self._take_remote(path, r_sha, l_sha is not None, state, active, res)
            elif r_sha == b_sha:
                if self.mode == MODE_PULL:
                    res.skipped.append(path)
                else:
                    push[path] = self._read(path, virtual)      # None = deleted here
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
                    if l_sha is not None:
                        self._backup(path, self._read(path, virtual))
                    self._take_remote(path, r_sha, l_sha is not None, state, active, res)
        del local, remote_sel, virtual

        state['head'] = head
        if push:
            names = ', '.join(sorted(set(p.rsplit('/', 1)[-1] for p in push))[:5])
            state['head'] = self.gh.commit(head, tree_sha, push, 'synkodi: %s updates %s%s' % (
                self.device, names, ' (+%d)' % (len(push) - 5) if len(push) > 5 else ''))
            for path, data in push.items():
                self._mark(state, path, git_sha(data) if data is not None else None, data)
                res.pushed.append(path)
        self._save_state(state)     # once per sync: the state file is big
        return res

    def _check_deletions(self, local, remote_sel, state, manifest):
        """Stop before a sync wipes many files here or on GitHub (e.g. a folder deleted by mistake)."""
        limit = manifest.get('max_deletes', MAX_DELETES)
        if not isinstance(limit, int) or isinstance(limit, bool):
            limit = MAX_DELETES
        here = there = 0
        for path in set(local) | set(remote_sel):
            if not path.startswith(PREFIX):
                continue
            l_sha, r_sha, b_sha = local.get(path), remote_sel.get(path), state['files'].get(path)
            if l_sha == r_sha:
                continue
            if l_sha is not None and r_sha is None and l_sha == b_sha:
                here += 1           # deleted on GitHub: it would be deleted here
            elif l_sha is None and r_sha is not None and r_sha == b_sha and self.mode == MODE_BOTH:
                there += 1          # deleted here: it would be deleted on GitHub
        if here > limit or there > limit:
            raise Refused('refusing to delete %d local and %d remote files (limit %d); '
                          'check the sync, or raise "max_deletes" in synkodi.json' % (here, there, limit))

    def _mark(self, state, path, sha, data=None):
        if sha is None:
            state['files'].pop(path, None)
            state['vbase'].pop(path, None)
            return
        state['files'][path] = sha
        if not path.startswith(PREFIX) and data is not None:
            state['vbase'][path] = load_json(data, None)

    def _take_remote(self, path, r_sha, exists_here, state, active, res):
        if path in active:
            v, old = active[path]
            blob = self.gh.blob(r_sha) if r_sha else None
            new = load_json(blob, v.empty()) if blob else v.empty()
            if len(old) >= 10 and len(new) * 5 < len(old):
                raise Refused('GitHub has %d entries in %s, this device %d: not applying it'
                              % (len(new), path, len(old)))
            v.apply(new)
            self._mark(state, path, r_sha, blob)
        elif r_sha is None:
            if exists_here:
                os.remove(self._local_path(path))
                res.deleted_local.append(path)
            self._mark(state, path, None)
            return
        else:
            if not safe_rel(path[len(PREFIX):]):
                self.log('ignoring unsafe path from GitHub: %r' % path)
                return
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

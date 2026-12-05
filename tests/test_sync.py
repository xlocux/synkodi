# -*- coding: utf-8 -*-
"""Sync engine tests with an in-memory fake GitHub and two simulated devices.
Usage: python tests/test_sync.py"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src', 'script.synkodi', 'resources'))
from synkodilib import sync  # noqa
from synkodilib.github import EmptyRepo, GitHubError  # noqa


class FakeGH(object):
    def __init__(self):
        self.blobs, self.commits, self.head_sha, self.fail_next = {}, {}, None, 0

    def _put(self, data):
        s = sync.git_sha(data)
        self.blobs[s] = data
        return s

    def head(self):
        if not self.head_sha:
            raise EmptyRepo(409, 'empty')
        return self.head_sha

    def init_empty(self, path, data, message):
        self._commit(None, {path: self._put(data)})

    def _commit(self, parent, tree):
        sha = hashlib.sha1(repr((parent, sorted(tree.items()))).encode()).hexdigest()
        self.commits[sha] = tree
        self.head_sha = sha

    def tree(self, sha):
        return dict(self.commits[sha]), sha

    def blob(self, sha):
        return self.blobs[sha]

    prefetched = 0

    def prefetch(self, wanted):
        self.prefetched += len(wanted)

    def commit(self, parent, base_tree, changes, message):
        if self.fail_next:
            self.fail_next -= 1
            self.head_sha = 'moved'
            self.commits['moved'] = self.commits[parent]
            raise GitHubError(422, 'not fast forward')
        tree = dict(self.commits[parent])
        for p, d in changes.items():
            if d is None:
                tree.pop(p, None)
            else:
                tree[p] = self._put(d)
        self._commit(parent, tree)
        return self.head_sha


class FakeFav(sync.Virtual):
    name, path = 'favourites', 'favourites.json'

    def __init__(self, items):
        self.items = items

    def empty(self):
        return []

    def read(self):
        return sorted(self.items, key=sync.fav_key)

    def apply(self, t):
        self.items = list(t)

    def merge(self, b, l, r):
        return sorted(sync.merge_list(b, l, r, sync.fav_key), key=sync.fav_key)


class FakeViewed(FakeFav):
    name, path = 's4me_viewed', 's4me/viewed.json'

    def empty(self):
        return {}

    def read(self):
        return json.loads(json.dumps(self.items))

    def apply(self, t):
        self.items = json.loads(json.dumps(t))

    def merge(self, b, l, r):
        return sync.merge_dict(b, l, r)


class Device(object):
    def __init__(self, gh, name, tmp):
        self.root = os.path.join(tmp, name, 'profile')
        os.makedirs(self.root)
        self.fav, self.viewed = FakeFav([]), FakeViewed({})
        self.gh, self.name = gh, name
        self.state = os.path.join(tmp, name, 'state.json')

    def write(self, rel, text):
        p = os.path.join(self.root, *rel.split('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w').write(text)

    def read(self, rel):
        return open(os.path.join(self.root, *rel.split('/'))).read()

    def exists(self, rel):
        return os.path.exists(os.path.join(self.root, *rel.split('/')))

    def sync(self, lite=False, **kw):
        return sync.Engine(self.gh, self.root, self.state, [self.fav, self.viewed],
                           device=self.name, **kw).run(lite=lite)


def f(title):
    return {'type': 'media', 'title': title, 'path': 'plugin://x/' + title}


def main():
    tmp = tempfile.mkdtemp()
    try:
        gh = FakeGH()
        a, b = Device(gh, 'A', tmp), Device(gh, 'B', tmp)

        # A: favourites, Stream4Me library, watched state, files that must be ignored
        a.fav.items = [f('Rai1'), f('Canale5')]
        a.viewed.items = {'123': {'1x1': 100, '1x2': 50}, '999': 3000}
        S = 'addon_data/plugin.video.s4me/videolibrary/Serie TV/Show [tt1]/1x01.strm'
        a.write(S, 'plugin://plugin.video.s4me/?x')
        a.write('addon_data/plugin.video.s4me/cache/x.json', 'cache')
        a.write('addon_data/plugin.video.s4me/db.sqlite', 'binary')
        a.write('addon_data/script.synkodi/settings.xml', 'TOKEN')
        r = a.sync()
        tree = gh.commits[gh.head_sha]
        assert 'profile/' + S in tree and 'favourites.json' in tree and 's4me/viewed.json' in tree
        assert not any('cache' in p or 'sqlite' in p or 'script.synkodi' in p for p in tree), tree.keys()
        print('A -> repo ok:', r)

        # B is new: downloads everything
        r = b.sync()
        assert b.read(S) == 'plugin://plugin.video.s4me/?x'
        assert sorted(x['title'] for x in b.fav.items) == ['Canale5', 'Rai1']
        assert b.viewed.items == a.viewed.items
        assert not b.exists('addon_data/script.synkodi/settings.xml')
        print('B <- repo ok:', r)

        # no changes: no commit
        head = gh.head_sha
        assert str(a.sync()) == str(sync.Result()) or not a.sync().pushed
        assert gh.head_sha == head
        print('idempotent sync ok')

        # concurrent changes: different favourites + different watched state
        a.fav.items.append(f('LA7'))
        b.fav.items = [x for x in b.fav.items if x['title'] != 'Rai1'] + [f('Iris')]
        b.viewed.items['123']['1x2'] = 900          # B watched more
        a.viewed.items['123']['1x3'] = 10           # A watched another episode
        a.sync()
        b.sync()
        a.sync()
        want = ['Canale5', 'Iris', 'LA7']
        assert sorted(x['title'] for x in a.fav.items) == want, a.fav.items
        assert sorted(x['title'] for x in b.fav.items) == want, b.fav.items
        assert a.viewed.items == b.viewed.items
        assert a.viewed.items['123'] == {'1x1': 100, '1x2': 900, '1x3': 10}, a.viewed.items
        print('favourites/watched merge ok')

        # converges: another round changes nothing (no ping-pong)
        head = gh.head_sha
        a.sync(); b.sync(); a.sync()
        assert gh.head_sha == head, 'ping-pong between devices'
        print('convergence ok')

        # new episode on A -> B, and a conflict on a non-virtual file
        a.write(S.replace('1x01', '1x02'), 'ep2')
        a.sync(); b.sync()
        assert b.read(S.replace('1x01', '1x02')) == 'ep2'
        a.write('sources.xml', '<a/>'); a.sync(); b.sync()
        a.write('sources.xml', '<a2/>'); b.write('sources.xml', '<b/>')
        a.sync()
        r = b.sync()
        assert b.read('sources.xml') == '<a2/>' and r.conflicts == ['profile/sources.xml']
        assert os.path.isdir(os.path.join(tmp, 'B', 'conflicts'))
        print('file conflict: remote wins + backup ok')

        # deletion propagated
        os.remove(os.path.join(a.root, *S.split('/')))
        a.sync(); b.sync()
        assert not b.exists(S)
        print('deletion ok')

        # concurrent push (422) -> retry
        a.write('sources.xml', '<a3/>')
        gh.fail_next = 1
        a.sync()
        assert gh.blobs[gh.commits[gh.head_sha]['profile/sources.xml']] == b'<a3/>'
        print('retry on 422 ok')

        # receive-only mode: does not upload
        b.write('sources.xml', '<local-b/>')
        head = gh.head_sha
        b.sync(mode=sync.MODE_PULL)
        assert gh.head_sha == head
        print('receive-only ok')

        # light sync: the resume point goes from A to B without touching the files
        a.sync(); b.sync()
        a.write(S.replace('1x01', '1x09'), 'nuovo-su-A')
        a.viewed.items['999'] = 1234                    # A stops at 1234 s
        r = a.sync(lite=True)
        assert r.pushed == ['s4me/viewed.json'], r.pushed
        r = b.sync(lite=True)
        assert b.viewed.items['999'] == 1234 and r.pulled == ['s4me/viewed.json'], r.pulled
        assert not b.exists(S.replace('1x01', '1x09')), 'the light sync must not download files'
        b.viewed.items['999'] = 2500                    # B carries on and stops further ahead
        b.sync(lite=True); a.sync(lite=True)
        assert a.viewed.items['999'] == 2500
        a.sync(); b.sync()   # the full sync also sends/fetches files
        assert b.exists(S.replace('1x01', '1x09'))
        print('light sync + resume across devices ok')
        print('\nALL TESTS PASSED')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_github_bulk():
    """chunked commit (few requests for many files) and zip prefetch."""
    import io, zipfile
    from synkodilib.github import GitHub

    calls = []

    class G(GitHub):
        def _req(self, method, path, body=None):
            calls.append((method, path))
            if path == '/git/trees':
                return {'sha': 't%d' % len(calls)}
            if path == '/git/blobs':
                return {'sha': 'blob%d' % len(calls)}
            if path == '/git/commits':
                return {'sha': 'c1'}
            if path.startswith('/git/ref/heads'):
                return {'object': {'sha': 'h1'}}
            return {}

        def _download(self, url, out):
            with zipfile.ZipFile(out, 'w') as z:
                for i in range(100):
                    z.writestr('repo-abc/profile/f%d.strm' % i, 'x%d' % i)
            out.seek(0)

    gh = G('u/r', 'tok')
    changes = dict(('profile/f%d.strm' % i, ('x%d' % i).encode()) for i in range(1000))
    changes['profile/bin.dat'] = bytes([255, 254, 0])
    gh.commit('p', 'base', changes, 'm')
    trees = [c for c in calls if c[1] == '/git/trees']
    assert len(calls) < 15 and len(trees) == 4, calls   # 1000 files -> 4 trees, 1 binary blob
    wanted = dict(('profile/f%d.strm' % i, sync.git_sha(('x%d' % i).encode())) for i in range(100))
    gh.prefetch(wanted)
    assert len(gh.cache) == 100 and gh.blob(wanted['profile/f7.strm']) == b'x7'
    assert len(gh.cache) == 99      # a blob is dropped from memory once it has been read
    print('chunked commit + zip prefetch ok (%d requests for 1001 files)' % len(calls))


def test_security():
    """paths from GitHub, mass deletions, token on redirects, restricted unpickling."""
    import pickle
    import urllib.request
    from synkodilib.github import GitHub, _SameHostRedirect

    # 1. unsafe relative paths are refused
    for bad in ('../x', 'a/../../x', '/etc/passwd', 'a//b', 'a' + chr(92) + 'b', 'C:/x', 'a/./b', '', 'a' + chr(0) + 'b'):
        assert not sync.safe_rel(bad), bad
    assert sync.safe_rel('addon_data/plugin.video.s4me/a b.json')
    sel = sync.Selector(sync.DEFAULT_MANIFEST, ['favourites'])
    assert not sel.match('addon_data/plugin.video.s4me/../../../x')
    # the token folder and credentials never match, even if a manifest includes everything
    evil = {'include': ['**'], 'exclude': []}
    sel = sync.Selector(evil, [])
    for rel in ('addon_data/script.synkodi/settings.xml', 'passwords.xml', 'keymaps/k.xml', 'advancedsettings.xml'):
        assert not sel.match(rel), rel
    # ...and a manifest cannot reach outside the local allow-list (e.g. autoexec.py, other add-ons)
    for rel in ('guisettings.xml', 'autoexec.py', 'addon_data/plugin.video.other/settings.xml'):
        assert not sel.match(rel), rel
    assert sel.match('addon_data/plugin.video.s4me/videolibrary/a.strm') and sel.match('sources.xml')

    # 2. a remote that suddenly lacks most files is refused, nothing is deleted here
    tmp = tempfile.mkdtemp()
    try:
        gh = FakeGH()
        a, b = Device(gh, 'A', tmp), Device(gh, 'B', tmp)
        for i in range(120):
            a.write('addon_data/plugin.video.s4me/videolibrary/Serie/f%d.strm' % i, 'x%d' % i)
        a.sync(); b.sync()
        assert b.exists('addon_data/plugin.video.s4me/videolibrary/Serie/f5.strm')
        tree = dict(gh.commits[gh.head_sha])
        gh._commit(gh.head_sha, dict((p, s) for p, s in tree.items() if '/f' not in p))   # wipe on GitHub
        try:
            b.sync()
            raise AssertionError('mass deletion was not refused')
        except sync.Refused:
            pass
        assert b.exists('addon_data/plugin.video.s4me/videolibrary/Serie/f5.strm')
        # and the other way round: files deleted here are not deleted on GitHub
        gh2 = FakeGH()
        c, d = Device(gh2, 'C', tmp), Device(gh2, 'D', tmp)
        for i in range(120):
            c.write('addon_data/plugin.video.s4me/videolibrary/Serie/f%d.strm' % i, 'x%d' % i)
        c.sync()
        shutil.rmtree(os.path.join(c.root, 'addon_data'))
        try:
            c.sync()
            raise AssertionError('mass deletion on GitHub was not refused')
        except sync.Refused:
            pass
        assert len([p for p in gh2.commits[gh2.head_sha] if '/f' in p]) == 120
        # a small deletion still goes through
        for i in range(3):
            d.write('addon_data/plugin.video.s4me/videolibrary/Serie/g%d.strm' % i, 'y')
        d.sync()
        os.remove(os.path.join(d.root, 'addon_data/plugin.video.s4me/videolibrary/Serie/g0.strm'))
        d.sync()
        assert 'profile/addon_data/plugin.video.s4me/videolibrary/Serie/g0.strm' not in gh2.commits[gh2.head_sha]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 3. the token is not forwarded to another host on a redirect
    h = _SameHostRedirect()
    req = urllib.request.Request('https://api.github.com/x', headers={'Authorization': 'Bearer secret'})
    same = h.redirect_request(req, None, 302, 'Found', {}, 'https://api.github.com/y')
    other = h.redirect_request(req, None, 302, 'Found', {}, 'https://evil.example/z')
    assert same.get_header('Authorization') == 'Bearer secret'
    assert other.get_header('Authorization') is None

    # 4. repository / branch names are validated
    for repo in ('a', 'a/b/c', 'a/b?x=1', '../b', 'a b/c'):
        try:
            GitHub(repo, 't')
            raise AssertionError(repo)
        except GitHubError:
            pass
    try:
        GitHub('a/b', 't', branch='x/../y')
        raise AssertionError('branch')
    except GitHubError:
        pass

    # 5. unpickling accepts data, refuses code
    import types
    for m in ('xbmc', 'xbmcvfs'):
        sys.modules.setdefault(m, types.ModuleType(m))
    from synkodilib.kodiglue import plain_loads

    class Evil(object):
        def __reduce__(self):
            return (os.getcwd, ())
    assert plain_loads(pickle.dumps({'1': 12.5, '2': {'1x01': 30}})) == {'1': 12.5, '2': {'1x01': 30}}
    try:
        plain_loads(pickle.dumps(Evil()))
        raise AssertionError('pickle with a function was accepted')
    except pickle.UnpicklingError:
        pass
    # 6. a remote list that suddenly holds far fewer entries is not applied
    tmp = tempfile.mkdtemp()
    try:
        gh = FakeGH()
        a, b = Device(gh, 'A', tmp), Device(gh, 'B', tmp)
        a.fav.items = [{'type': 'window', 'title': 'f%d' % i, 'path': 'p%d' % i} for i in range(20)]
        a.sync(); b.sync()
        assert len(b.fav.items) == 20
        a.fav.items = []
        a.sync()
        try:
            b.sync()
            raise AssertionError('emptied favourites were applied')
        except sync.Refused:
            pass
        assert len(b.fav.items) == 20
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 7. token store: with no private folder the setting is not rewritten on every read;
    #    with one, a typed token moves there and clearing removes it
    from synkodilib import vault

    class FakeAddon(object):
        def __init__(self, v):
            self.v, self.writes = v, 0

        def getSetting(self, k):
            return self.v

        def setSetting(self, k, v):
            self.v, self.writes = v, self.writes + 1
    vault._private_dir = lambda: None
    ad = FakeAddon('tok123')
    for _ in range(5):
        assert vault.load(ad) == 'tok123'
    assert ad.writes == 0
    priv = tempfile.mkdtemp()
    try:
        vault._private_dir = lambda: priv
        assert vault.load(ad) == 'tok123' and ad.v == vault.MARK and ad.writes == 1
        assert vault.load(ad) == 'tok123' and ad.writes == 1
        vault.save(ad, '')
        assert not os.path.exists(os.path.join(priv, vault.FILE)) and vault.load(ad) == ''
    finally:
        shutil.rmtree(priv, ignore_errors=True)

    # 8. light sync does not download the tree when GitHub and this device are unchanged
    tmp = tempfile.mkdtemp()
    try:
        gh = FakeGH()
        a = Device(gh, 'A', tmp)
        a.fav.items = [f('x')]
        a.sync()
        seen = []
        orig = gh.tree
        gh.tree = lambda sha: (seen.append(sha), orig(sha))[1]
        a.sync(lite=True)
        assert not seen, 'light sync downloaded the tree for nothing'
        a.fav.items = [f('x'), f('y')]
        a.sync(lite=True)
        assert seen and len(gh.blobs) > 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 9. clean-up keeps the logs and the scrapers folder (the TMDb scrapers need it), removes the rest
    for m in ('xbmcgui',):
        sys.modules.setdefault(m, types.ModuleType(m))
    sys.modules['xbmcvfs'].translatePath = lambda p: p
    from synkodilib import clean
    tmp = tempfile.mkdtemp()
    try:
        open(os.path.join(tmp, 'kodi.log'), 'w').write('log')
        open(os.path.join(tmp, 'x.tmp'), 'w').write('1234')
        os.makedirs(os.path.join(tmp, 'scrapers', 'tmdb'))
        open(os.path.join(tmp, 'scrapers', 'tmdb', '1.pickle'), 'w').write('12')
        assert clean.wipe(tmp) == 6
        assert sorted(os.listdir(tmp)) == ['kodi.log', 'scrapers'] and os.listdir(os.path.join(tmp, 'scrapers')) == ['tmdb'] and os.listdir(os.path.join(tmp, 'scrapers', 'tmdb')) == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 10. phone remote: pure helpers (resume order, channel match, Stream4Me address)
    sys.modules['xbmcgui'].WindowDialog = object
    sys.modules['xbmcgui'].Window = object
    sys.modules['xbmcaddon'] = sys.modules.get('xbmcaddon') or types.ModuleType('xbmcaddon')
    from synkodilib import remote
    root = tempfile.mkdtemp()
    try:
        for sub, name, nfo, files in (('Serie TV', 'Show [tt1]', 'tvshow.nfo', ['1x05.strm']), ('Film', 'Movie [tt2]', 'Movie [tt2].nfo', ['Movie.strm'])):
            d = os.path.join(root, sub, name)
            os.makedirs(d)
            open(os.path.join(d, nfo), 'w').write('https://www.themoviedb.org/%s/%d\n{}' % ('tv' if sub == 'Serie TV' else 'movie', 7 if sub == 'Serie TV' else 9))
            for fn in files:
                open(os.path.join(d, fn), 'w').write('plugin://x')
        lib = remote.library(root)
        assert set(lib) == {('tv', '7'), ('movie', '9')}
        got = remote.pick([('9', 600.0), ('7', {'1x4': 0, '1x5': 120.0}), ('8', 50.0), ('7', {'1x4': 0})], lib)
        assert [(g['label'], g['mins']) for g in got] == [('Movie', 10), ('Show 1x05', 2)], got
    finally:
        shutil.rmtree(root, ignore_errors=True)
    chans = [{'label': 'Rai 2', 'channelid': 1}, {'label': 'Rai 2 HD', 'channelid': 2}, {'label': 'La7', 'channelid': 3}]
    assert remote.pick_channel(chans, 'rai 2')['channelid'] == 1       # exact beats longer match
    assert remote.pick_channel(chans, 'la')['channelid'] == 3 and remote.pick_channel(chans, 'xyz') is None
    assert remote.pick_channel(chans, '') is None
    import base64 as b64, urllib.parse as up
    u = remote.s4me_url(channel='globalsearch', action='Search', text='Dan da dan', folder=False)
    back = json.loads(b64.b64decode(up.unquote(u.split('?')[1])))
    assert back == {'channel': 'globalsearch', 'action': 'Search', 'text': 'Dan da dan', 'folder': False}
    # 11. Synkodi Lite is generated from the same sources and installs nothing
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
    import build_repo
    src = os.path.join(build_repo.SRC, 'script.synkodi')
    lite = dict(build_repo.lite_files(build_repo.from_folder(src), '9.9.9'))
    assert b'script.synkodi.lite' in lite['addon.xml'] and b'plugin.video' not in lite['addon.xml']
    assert b'ADDONS = []' in lite['resources/synkodilib/setup.py']
    assert b'Add-on status / reinstall' not in lite['default.py'] and b'script.synkodi.lite' in lite['resources/settings.xml']
    assert b'PORT = 8766' in lite['resources/synkodilib/remote.py']
    print('lite ok')

    print('security checks ok')


if __name__ == '__main__':
    test_github_bulk()
    test_security()
    main()

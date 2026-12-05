# -*- coding: utf-8 -*-
"""Test del motore di sync con un GitHub finto in memoria e due Firestick finte.
Uso: python tests/test_sync.py"""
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

        # A: preferiti, videoteca S4Me, visti, un file da ignorare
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

        # B nuova: scarica tutto
        r = b.sync()
        assert b.read(S) == 'plugin://plugin.video.s4me/?x'
        assert sorted(x['title'] for x in b.fav.items) == ['Canale5', 'Rai1']
        assert b.viewed.items == a.viewed.items
        assert not b.exists('addon_data/script.synkodi/settings.xml')
        print('B <- repo ok:', r)

        # nessuna modifica: niente commit
        head = gh.head_sha
        assert str(a.sync()) == str(sync.Result()) or not a.sync().pushed
        assert gh.head_sha == head
        print('sync idempotente ok')

        # modifiche concorrenti: preferiti diversi + visti diversi
        a.fav.items.append(f('LA7'))
        b.fav.items = [x for x in b.fav.items if x['title'] != 'Rai1'] + [f('Iris')]
        b.viewed.items['123']['1x2'] = 900          # B ha visto di piu'
        a.viewed.items['123']['1x3'] = 10           # A ha visto un altro episodio
        a.sync()
        b.sync()
        a.sync()
        want = ['Canale5', 'Iris', 'LA7']
        assert sorted(x['title'] for x in a.fav.items) == want, a.fav.items
        assert sorted(x['title'] for x in b.fav.items) == want, b.fav.items
        assert a.viewed.items == b.viewed.items
        assert a.viewed.items['123'] == {'1x1': 100, '1x2': 900, '1x3': 10}, a.viewed.items
        print('merge preferiti/visti ok')

        # converge: altro giro non cambia nulla (niente ping-pong)
        head = gh.head_sha
        a.sync(); b.sync(); a.sync()
        assert gh.head_sha == head, 'ping-pong tra dispositivi'
        print('convergenza ok')

        # nuovo episodio su A -> B, e conflitto su file non virtuale
        a.write(S.replace('1x01', '1x02'), 'ep2')
        a.sync(); b.sync()
        assert b.read(S.replace('1x01', '1x02')) == 'ep2'
        a.write('sources.xml', '<a/>'); a.sync(); b.sync()
        a.write('sources.xml', '<a2/>'); b.write('sources.xml', '<b/>')
        a.sync()
        r = b.sync()
        assert b.read('sources.xml') == '<a2/>' and r.conflicts == ['profile/sources.xml']
        assert os.path.isdir(os.path.join(tmp, 'B', 'conflicts'))
        print('conflitto file: vince il remoto + backup ok')

        # cancellazione propagata
        os.remove(os.path.join(a.root, *S.split('/')))
        a.sync(); b.sync()
        assert not b.exists(S)
        print('cancellazione ok')

        # push concorrente (422) -> riprova
        a.write('sources.xml', '<a3/>')
        gh.fail_next = 1
        a.sync()
        assert gh.blobs[gh.commits[gh.head_sha]['profile/sources.xml']] == b'<a3/>'
        print('retry su 422 ok')

        # modalita' solo-ricezione: non carica
        b.write('sources.xml', '<local-b/>')
        head = gh.head_sha
        b.sync(mode=sync.MODE_PULL)
        assert gh.head_sha == head
        print('solo ricezione ok')

        # sync leggera: il punto di ripresa passa da A a B senza toccare i file
        a.sync(); b.sync()
        a.write(S.replace('1x01', '1x09'), 'nuovo-su-A')
        a.viewed.items['999'] = 1234                    # A si ferma a 1234 s
        r = a.sync(lite=True)
        assert r.pushed == ['s4me/viewed.json'], r.pushed
        r = b.sync(lite=True)
        assert b.viewed.items['999'] == 1234 and r.pulled == ['s4me/viewed.json'], r.pulled
        assert not b.exists(S.replace('1x01', '1x09')), 'la sync leggera non deve scaricare file'
        b.viewed.items['999'] = 2500                    # B prosegue e si ferma piu' avanti
        b.sync(lite=True); a.sync(lite=True)
        assert a.viewed.items['999'] == 2500
        a.sync(); b.sync()   # la completa invia/recupera anche i file
        assert b.exists(S.replace('1x01', '1x09'))
        print('sync leggera + ripresa tra dispositivi ok')
        print('\nTUTTI I TEST OK')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_github_bulk():
    """commit a blocchi (poche richieste per molti file) e prefetch via zip."""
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

        def _download(self, url):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as z:
                for i in range(100):
                    z.writestr('repo-abc/profile/f%d.strm' % i, 'x%d' % i)
            return buf.getvalue()

    gh = G('u/r', 'tok')
    changes = dict(('profile/f%d.strm' % i, ('x%d' % i).encode()) for i in range(1000))
    changes['profile/bin.dat'] = bytes([255, 254, 0])
    gh.commit('p', 'base', changes, 'm')
    trees = [c for c in calls if c[1] == '/git/trees']
    assert len(calls) < 15 and len(trees) == 4, calls   # 1000 file -> 4 alberi, 1 blob binario
    wanted = dict(('profile/f%d.strm' % i, sync.git_sha(('x%d' % i).encode())) for i in range(100))
    gh.prefetch(wanted)
    assert len(gh.cache) == 100 and gh.blob(wanted['profile/f7.strm']) == b'x7'
    print('commit a blocchi + prefetch zip ok (%d richieste per 1001 file)' % len(calls))


if __name__ == '__main__':
    test_github_bulk()
    main()

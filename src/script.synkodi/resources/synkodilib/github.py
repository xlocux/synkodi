# -*- coding: utf-8 -*-
"""Client minimale per la GitHub REST API (solo libreria standard).

Usa la Git Data API cosi' ogni sincronizzazione e' UN solo commit atomico,
anche se cambiano molti file.
"""
import base64
import hashlib
import io
import json
import os
import ssl
import urllib.error
import urllib.request
import zipfile

API = 'https://api.github.com'


class GitHubError(Exception):
    def __init__(self, status, message):
        Exception.__init__(self, '%s: %s' % (status, message))
        self.status = status


class EmptyRepo(GitHubError):
    pass


def _ssl_context(cafile=None):
    if cafile and os.path.isfile(cafile):
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


class GitHub(object):
    def __init__(self, repo, token, branch='main', cafile=None, timeout=30):
        self.repo = repo.strip().strip('/')
        self.token = token.strip()
        self.branch = branch.strip() or 'main'
        self.timeout = timeout
        self.ctx = _ssl_context(cafile)
        self.cache = {}   # sha -> contenuto, riempita da prefetch()

    # -- HTTP -------------------------------------------------------------
    def _req(self, method, path, body=None):
        url = path if path.startswith('http') else '%s/repos/%s%s' % (API, self.repo, path)
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header('Accept', 'application/vnd.github+json')
        req.add_header('Authorization', 'Bearer ' + self.token)
        req.add_header('X-GitHub-Api-Version', '2022-11-28')
        req.add_header('User-Agent', 'synkodi')
        if data is not None:
            req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
                raw = r.read()
                return json.loads(raw.decode('utf-8')) if raw else None
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode('utf-8')).get('message', '')
            except Exception:
                msg = e.reason
            if e.code == 409 and 'empty' in str(msg).lower():
                raise EmptyRepo(e.code, msg)
            raise GitHubError(e.code, msg)

    # -- lettura ----------------------------------------------------------
    def head(self):
        """sha del commit in cima al ramo (EmptyRepo se il repo e' vuoto)."""
        try:
            ref = self._req('GET', '/git/ref/heads/%s' % self.branch)
        except GitHubError as e:
            if e.status == 404:
                # ref assente: repo vuoto oppure ramo inesistente
                info = self._req('GET', '')
                if info.get('size', 0) == 0:
                    raise EmptyRepo(409, 'Git Repository is empty.')
            raise
        return ref['object']['sha']

    def tree(self, commit_sha):
        """{percorso: blob_sha} di tutti i file del commit."""
        commit = self._req('GET', '/git/commits/%s' % commit_sha)
        t = self._req('GET', '/git/trees/%s?recursive=1' % commit['tree']['sha'])
        if t.get('truncated'):
            raise GitHubError(0, 'albero troppo grande: riduci i file sincronizzati')
        return dict((e['path'], e['sha']) for e in t['tree'] if e['type'] == 'blob'), commit['tree']['sha']

    def blob(self, sha):
        if sha in self.cache:
            return self.cache[sha]
        b = self._req('GET', '/git/blobs/%s' % sha)
        return base64.b64decode(b['content'])

    def _download(self, url):
        req = urllib.request.Request(url)
        req.add_header('Authorization', 'Bearer ' + self.token)
        req.add_header('User-Agent', 'synkodi')
        with urllib.request.urlopen(req, timeout=300, context=self.ctx) as r:
            return r.read()

    def prefetch(self, wanted, threshold=25):
        """wanted: {percorso: sha}. Se sono tanti scarica TUTTO il repo in un solo zip
        (1 richiesta invece di una per file) e riempie la cache dei blob richiesti."""
        if len(wanted) <= threshold:
            return
        data = self._download('%s/repos/%s/zipball/%s' % (API, self.repo, self.head()))
        want = set(wanted.values())
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.is_dir() or '/' not in info.filename:
                    continue
                path = info.filename.split('/', 1)[1]
                if path not in wanted:
                    continue
                content = z.read(info)
                sha = hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()
                if sha in want:
                    self.cache[sha] = content

    # -- scrittura --------------------------------------------------------
    def init_empty(self, path, data, message):
        """Primo commit su un repo vuoto (la Git Data API non funziona finche' e' vuoto)."""
        self._req('PUT', '/contents/%s' % path, {
            'message': message,
            'content': base64.b64encode(data).decode('ascii'),
            'branch': self.branch,
        })

    def commit(self, parent_sha, base_tree, changes, message):
        """changes: {percorso: bytes | None (cancella)}. Ritorna il nuovo sha.

        Solleva GitHubError(422) se nel frattempo un'altra Firestick ha fatto push.
        """
        # Un albero costruito a blocchi, con il testo inline (niente un POST per ogni blob:
        # GitHub limita le scritture a ~80 al minuto). Solo i file non UTF-8 usano un blob.
        base, entries, size = base_tree, [], 0
        tree_sha = base_tree

        def flush():
            nonlocal entries, size, tree_sha
            if entries:
                tree_sha = self._req('POST', '/git/trees', {'base_tree': tree_sha, 'tree': entries})['sha']
            entries, size = [], 0

        for path, data in sorted(changes.items()):
            entry = {'path': path, 'mode': '100644', 'type': 'blob'}
            if data is None:
                entry['sha'] = None
            else:
                try:
                    entry['content'] = data.decode('utf-8')
                    size += len(data)
                except UnicodeDecodeError:
                    b = self._req('POST', '/git/blobs', {
                        'content': base64.b64encode(data).decode('ascii'), 'encoding': 'base64'})
                    entry['sha'] = b['sha']
            entries.append(entry)
            if len(entries) >= 300 or size >= 2 * 1024 * 1024:
                flush()
        flush()
        tree = {'sha': tree_sha}
        commit = self._req('POST', '/git/commits', {
            'message': message, 'tree': tree['sha'], 'parents': [parent_sha]})
        self._req('PATCH', '/git/refs/heads/%s' % self.branch, {'sha': commit['sha'], 'force': False})
        return commit['sha']

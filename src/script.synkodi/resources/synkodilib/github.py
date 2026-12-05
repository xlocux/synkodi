# -*- coding: utf-8 -*-
"""Minimal client for the GitHub REST API (standard library only).

Uses the Git Data API so every sync is ONE atomic commit,
even when many files change.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

API = 'https://api.github.com'
MAX_DOWNLOAD = 64 * 1024 * 1024    # whole-repo zip, kept on disk, never in memory
MAX_ZIP_FILE = 4 * 1024 * 1024     # a bigger file inside the zip is skipped
_REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
_BRANCH_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_./-]*\Z')


class GitHubError(Exception):
    def __init__(self, status, message):
        Exception.__init__(self, '%s: %s' % (status, message))
        self.status = status


class EmptyRepo(GitHubError):
    pass


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """urllib re-sends the Authorization header to wherever a redirect points.
    Drop it when the redirect leaves the original host, so the token never goes elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            new.remove_header('Authorization')
        return new


def _ssl_context(cafile=None):
    if cafile and os.path.isfile(cafile):
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


class GitHub(object):
    def __init__(self, repo, token, branch='main', cafile=None, timeout=30, tmp=None):
        self.repo = repo.strip().strip('/')
        self.token = token.strip()
        self.branch = branch.strip() or 'main'
        if not _REPO_RE.match(self.repo) or any(set(x) == {'.'} for x in self.repo.split('/')):
            raise GitHubError(0, 'repository must look like owner/name')
        if not _BRANCH_RE.match(self.branch) or '..' in self.branch:
            raise GitHubError(0, 'invalid branch name')
        self.timeout = timeout
        self.tmp = tmp          # folder for the temporary zip (None: system default)
        self.ctx = _ssl_context(cafile)
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self.ctx), _SameHostRedirect)
        self.cache = {}   # sha -> content, filled by prefetch(), each entry is dropped when read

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
            with self._opener.open(req, timeout=self.timeout) as r:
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

    # -- read ----------------------------------------------------------
    def head(self):
        """sha of the commit at the tip of the branch (EmptyRepo if the repo is empty)."""
        try:
            ref = self._req('GET', '/git/ref/heads/%s' % self.branch)
        except GitHubError as e:
            if e.status == 404:
                # missing ref: empty repo or non-existent branch
                info = self._req('GET', '')
                if info.get('size', 0) == 0:
                    raise EmptyRepo(409, 'Git Repository is empty.')
            raise
        return ref['object']['sha']

    def tree(self, commit_sha):
        """{path: blob_sha} of every file in the commit."""
        commit = self._req('GET', '/git/commits/%s' % commit_sha)
        t = self._req('GET', '/git/trees/%s?recursive=1' % commit['tree']['sha'])
        if t.get('truncated'):
            raise GitHubError(0, 'tree too large: reduce the synced files')
        return dict((e['path'], e['sha']) for e in t['tree'] if e['type'] == 'blob'), commit['tree']['sha']

    def blob(self, sha):
        if sha in self.cache:
            return self.cache.pop(sha)
        b = self._req('GET', '/git/blobs/%s' % sha)
        return base64.b64decode(b['content'])

    def _download(self, url, out):
        """stream url into the open file `out`, at most MAX_DOWNLOAD bytes."""
        req = urllib.request.Request(url)
        req.add_header('Authorization', 'Bearer ' + self.token)
        req.add_header('User-Agent', 'synkodi')
        with self._opener.open(req, timeout=300) as r:
            shutil.copyfileobj(r, out, 64 * 1024)
            if out.tell() > MAX_DOWNLOAD:
                raise GitHubError(0, 'download too large')
        out.seek(0)

    def prefetch(self, wanted, threshold=25):
        """wanted: {path: sha}. When there are many, download the WHOLE repo as one zip
        (1 request instead of one per file) and fill the cache with the wanted blobs."""
        if len(wanted) <= threshold:
            return
        want = set(wanted.values())
        with tempfile.TemporaryFile(dir=self.tmp) as tmp:
            self._download('%s/repos/%s/zipball/%s' % (API, self.repo, self.head()), tmp)
            self._fill_cache(tmp, wanted, want)

    def _fill_cache(self, fileobj, wanted, want):
        with zipfile.ZipFile(fileobj) as z:
            for info in z.infolist():
                if info.is_dir() or '/' not in info.filename or info.file_size > MAX_ZIP_FILE:
                    continue
                path = info.filename.split('/', 1)[1]
                if path not in wanted:
                    continue
                content = z.read(info)
                sha = hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()
                if sha in want:
                    self.cache[sha] = content

    # -- write --------------------------------------------------------
    def init_empty(self, path, data, message):
        """First commit on an empty repo (the Git Data API does not work while it is empty)."""
        self._req('PUT', '/contents/%s' % path, {
            'message': message,
            'content': base64.b64encode(data).decode('ascii'),
            'branch': self.branch,
        })

    def commit(self, parent_sha, base_tree, changes, message):
        """changes: {path: bytes | None (delete)}. Returns the new sha.

        Raises GitHubError(422) if another device pushed in the meantime.
        """
        # One tree built in chunks with inline text (no POST per blob:
        # GitHub limits writes to ~80 per minute). Only non-UTF-8 files use a blob.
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

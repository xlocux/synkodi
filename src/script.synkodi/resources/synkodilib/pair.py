# -*- coding: utf-8 -*-
"""Enter the GitHub repo/token from a phone: the TV shows a QR code, the phone opens a tiny form.

A one-time random URL path guards the form; the server stops after the first save or after a timeout.
The page is served over plain HTTP on the local network only.
"""
import base64
import hmac
import html
import os
import secrets
import socket
import struct
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import xbmc
import xbmcgui
from xbmcvfs import translatePath as translate

from . import app, vault  # noqa: E402
from .github import EmptyRepo, GitHub, GitHubError  # noqa: E402

TIMEOUT = 300
PAGE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta name=color-scheme content=dark>
<title>Synkodi</title>
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0b1220;color:#e8eef7;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.card{width:100%;max-width:26em;margin:1em;padding:1.6em;background:#131c2e;border:1px solid #22304a;
border-radius:18px;box-shadow:0 10px 40px rgba(0,0,0,.45);text-align:center}
.logo{width:96px;height:96px;border-radius:20px}
h1{margin:.5em 0 .1em;font-size:1.5em}
.sub{margin:0 0 1.2em;color:#8fa3bf;font-size:.95em}
label{display:block;text-align:left;margin:.9em 0 .3em;color:#8fa3bf;font-size:.85em}
input{width:100%;padding:.8em;font-size:1.05em;color:#e8eef7;background:#0b1220;border:1px solid #2b3c5c;
border-radius:10px;outline:none}
input:focus{border-color:#18b8e8}
button{width:100%;margin-top:1.4em;padding:.9em;font-size:1.1em;font-weight:600;color:#06222d;
background:#18b8e8;border:0;border-radius:10px}
.pw{position:relative}.pw input{padding-right:3em}
.eye{position:absolute;right:.3em;top:50%;transform:translateY(-50%);width:2.4em;height:2.4em;margin:0;padding:0;
background:none;border:0;color:#8fa3bf;cursor:pointer;display:flex;align-items:center;justify-content:center}
.eye svg{width:1.4em;height:1.4em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.eye .off{display:none}.eye.on .off{display:block}.eye.on .show{display:none}
.ok{color:#5be3a1;font-size:1.2em}.err{color:#ff7a7a}
.note{margin-top:1.2em;color:#6d819e;font-size:.8em}
</style>
<body><div class=card>
<img class=logo src="@@LOGO@@" alt="Synkodi">
<h1>Synkodi</h1><p class=sub>Connect this device to GitHub</p>
@@BODY@@
</div></body></html>"""
FORM = """<form method=post>
<label>Config repository (owner/name)</label>
<input name=repo value="@@REPO@@" autocapitalize=off autocomplete=off spellcheck=false>
<label>Fine-grained access token</label>
<div class=pw><input id=tok name=token type=password autofocus autocapitalize=off autocomplete=off spellcheck=false>
<button type=button class=eye id=eye aria-label="Show or hide token" onclick="var t=document.getElementById('tok'),b=document.getElementById('eye'),h=t.type=='password';t.type=h?'text':'password';b.className=h?'eye on':'eye'">
<svg class=show viewBox="0 0 24 24"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx=12 cy=12 r=3 /></svg>
<svg class=off viewBox="0 0 24 24"><path d="M17.9 17.9A10.9 10.9 0 0 1 12 19C5 19 1 12 1 12a19 19 0 0 1 5.1-5.9M9.9 5.1A10.4 10.4 0 0 1 12 5c7 0 11 7 11 7a19 19 0 0 1-3.2 4.2M1 1l22 22"/></svg></button></div>
<button>Save on the TV</button></form>
<p class=note>Sent over your local network only, straight to the TV.</p>"""


def solid_png(path, rgb=(0, 0, 0)):
    """Write a 16x16 solid-colour PNG (used as an opaque window background)."""
    raw = b''.join(bytes([0]) + bytes(rgb) * 16 for _ in range(16))

    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    sig = bytes([137, 80, 78, 71, 13, 10, 26, 10])
    with open(path, 'wb') as f:
        f.write(sig + chunk(b'IHDR', struct.pack('>IIBBBBB', 16, 16, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def make_qr(url, png):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'lib'))
    import segno
    segno.make(url, error='m').save(png, kind='png', scale=10, border=4)


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))  # no packet is sent
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


class _Window(xbmcgui.WindowDialog):
    def __init__(self, png, url, bg, logo):
        super().__init__()
        self.addControl(xbmcgui.ControlImage(0, 0, 1280, 720, bg))
        self.addControl(xbmcgui.ControlLabel(40, 20, 1200, 60, 'Scan with your phone (same Wi-Fi)',
                                             font='font30', textColor='0xFFFFFFFF', alignment=2))
        self.addControl(xbmcgui.ControlImage(480, 90, 320, 320, png))
        self.addControl(xbmcgui.ControlImage(590, 418, 100, 100, logo))      # the Synkodi icon, below the code
        self.addControl(xbmcgui.ControlLabel(40, 530, 1200, 60, url, font='font14', alignment=2,
                                             textColor='0xFFFFFFFF'))
        self.addControl(xbmcgui.ControlLabel(40, 620, 1200, 60, 'Back to cancel', font='font13', alignment=2,
                                             textColor='0xFFAAAAAA'))
        self.cancelled = False

    def onAction(self, action):
        if action.getId() in (9, 10, 13, 92):
            self.cancelled = True


def _logo_uri(addon):
    """The add-on icon as a data: URI, so the page needs no second request."""
    try:
        with open(os.path.join(translate(addon.getAddonInfo('path')), 'icon.png'), 'rb') as f:
            return 'data:image/png;base64,' + base64.b64encode(f.read()).decode('ascii')
    except OSError:
        return 'data:,'


def _check(repo, token):
    """Ask GitHub if this token can read the repo. Returns '' if fine, else a message."""
    try:
        GitHub(repo, token, cafile=app.cafile()).head()
    except EmptyRepo:
        return ''           # brand new repo: the first sync fills it
    except GitHubError as e:
        if e.status == 401:
            return 'GitHub rejected this token (typo, or expired).'
        if e.status in (403, 404):
            return 'The repository was not found, or this token cannot access it.'
        return 'GitHub error: %s' % e
    except Exception as e:
        return 'Could not reach GitHub: %s' % e
    return ''


class _Server(ThreadingHTTPServer):
    daemon_threads = True       # a stalled browser connection must not block the form


def run():
    a = app.addon()
    secret = secrets.token_urlsafe(12)
    path = '/' + secret
    logo = _logo_uri(a)
    done = threading.Event()

    class H(BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *args):
            pass

        def _send(self, body, code=200):
            data = PAGE.replace('@@LOGO@@', logo).replace('@@BODY@@', body).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'; form-action 'self'")
            self.end_headers()
            self.wfile.write(data)

        def _ok_path(self):
            return hmac.compare_digest(self.path.encode('utf-8', 'replace'), path.encode('utf-8'))

        def do_GET(self):
            if not self._ok_path() or done.is_set():
                return self._send('<p class=err>Not found.</p>', 404)
            self._send(FORM.replace('@@REPO@@', html.escape(a.getSetting('gh_repo'), quote=True)))

        def do_POST(self):
            if not self._ok_path() or done.is_set():
                return self._send('<p class=err>Not found.</p>', 404)
            try:
                n = min(int(self.headers.get('Content-Length') or 0), 8192)
            except ValueError:
                n = 0
            f = parse_qs(self.rfile.read(n).decode('utf-8', 'replace'))
            repo = (f.get('repo') or [''])[0].strip() or a.getSetting('gh_repo').strip()
            token = (f.get('token') or [''])[0].strip()
            form = FORM.replace('@@REPO@@', html.escape(repo, quote=True))
            if not token:
                return self._send('<p class=err>Token is empty.</p>' + form)
            problem = _check(repo, token)
            if problem:
                return self._send('<p class=err>%s</p>' % html.escape(problem) + form)
            a.setSetting('gh_repo', repo)
            vault.save(a, token)
            self._send('<p class=ok>&#10003; Saved on the TV</p><p class=sub>You can close this page.</p>')
            done.set()

    srv = _Server(('0.0.0.0', 0), H)
    url = 'http://%s:%d%s' % (local_ip(), srv.server_address[1], path)
    folder = translate(a.getAddonInfo('profile'))
    os.makedirs(folder, exist_ok=True)
    png = os.path.join(folder, 'pair.png')
    bg = os.path.join(folder, 'pair_bg.png')
    make_qr(url, png)
    solid_png(bg)

    win = _Window(png, url, bg, translate(a.getAddonInfo('icon')))
    win.show()
    end = time.time() + TIMEOUT
    mon = xbmc.Monitor()
    try:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        # waitForAbort lets Kodi deliver onAction callbacks to the window while we wait
        while not done.is_set() and not win.cancelled and time.time() < end:
            if mon.waitForAbort(0.3):
                break
    finally:
        win.close()
        srv.shutdown()
        srv.server_close()
        for f in (png, bg):
            try:
                os.remove(f)
            except OSError:
                pass
    if done.is_set():
        xbmcgui.Dialog().ok('Synkodi', 'Token saved. You can now run "Sync now".')
        return True
    return False

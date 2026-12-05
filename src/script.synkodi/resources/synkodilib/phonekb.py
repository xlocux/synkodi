# -*- coding: utf-8 -*-
"""Optional: type into Kodi's on-screen keyboard from a phone.

While the keyboard is open, a small QR code is drawn on it. The phone opens a one-line form
behind a one-time random address; every letter typed is sent to the keyboard with Input.SendText.
The server lives only as long as the keyboard stays open. Plain HTTP on the local network.
"""
import hmac
import html
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs

import xbmc
import xbmcgui
from xbmcvfs import translatePath as translate

from . import app
from .pair import _Server, _logo_uri, local_ip, make_qr

KEYBOARD = 10103        # WINDOW_DIALOG_KEYBOARD
KEEP = 12
# Stream4Me keeps every search it runs here ("Saved searches"): entries are dicts or "text{}..." strings
S4ME_SEARCHES = 'special://profile/addon_data/plugin.video.s4me/settings_channels/search_data.json'


def recent():
    """The latest searches saved by Stream4Me, newest first (empty if there are none)."""
    try:
        with open(translate(S4ME_SEARCHES), encoding='utf-8') as f:
            items = json.load(f)['settings']['saved_searches_list']
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = []
    for it in items:
        text = (it.get('text') or it.get('title') or '') if isinstance(it, dict) else str(it).split('{}')[0]
        text = text.strip()
        if text and text.lower() not in [t.lower() for t in out]:
            out.append(text)
    return out[:KEEP]


PAGE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta name=color-scheme content=dark>
<title>Synkodi keyboard</title>
<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0b1220;color:#e8eef7;font-family:system-ui,sans-serif}.c{width:100%;max-width:26em;margin:1em;padding:1.4em;
background:#131c2e;border:1px solid #22304a;border-radius:18px;text-align:center}img{width:72px;height:72px;border-radius:16px}
input{width:100%;margin:1em 0;padding:.8em;font-size:1.2em;color:#e8eef7;background:#0b1220;border:1px solid #2b3c5c;border-radius:10px}
button.chip{width:auto;margin:.2em;padding:.45em .8em;font-size:.95em;font-weight:400;color:#e8eef7;background:#22304a;border-radius:999px}
button{width:100%;padding:.9em;font-size:1.1em;font-weight:600;color:#06222d;background:#18b8e8;border:0;border-radius:10px}</style>
<body><div class=c><img src="@@LOGO@@" alt=""><h2>Type on the TV</h2>
<input id=t autofocus autocomplete=off autocapitalize=off spellcheck=false maxlength=200>
<button id=ok>OK</button><div id=h>@@HIST@@</div></div>
<script>var t=document.getElementById('t');function send(d){fetch(location.href,{method:'POST',
headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'text='+encodeURIComponent(t.value)+(d?'&done=1':'')})}
document.getElementById('h').onclick=function(e){var b=e.target.closest('button');if(b){t.value=b.dataset.t;send(0)}};t.oninput=function(){send(0)};t.onkeydown=function(e){if(e.key=='Enter')send(1)};document.getElementById('ok').onclick=function(){send(1)}</script></html>"""


class Session(object):
    """Server + QR code for one opening of the keyboard. close() undoes everything."""

    def __init__(self):
        a = app.addon()
        secret = '/' + secrets.token_urlsafe(9)
        chips = ''.join('<button type=button class=chip data-t="%s">%s</button>'
                        % (html.escape(t, quote=True), html.escape(t)) for t in recent())
        page = PAGE.replace('@@LOGO@@', _logo_uri(a)).replace('@@HIST@@', chips).encode('utf-8')

        class H(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *args):
                pass

            def _ok(self):
                return hmac.compare_digest(self.path.encode('utf-8', 'replace'), secret.encode('utf-8'))

            def _reply(self, code, body=b''):
                self.send_response(code)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Security-Policy', "default-src 'none'; img-src data:; "
                                 "style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._reply(200, page) if self._ok() else self._reply(404)

            def do_POST(self):
                if not self._ok():
                    return self._reply(404)
                try:
                    n = min(int(self.headers.get('Content-Length') or 0), 2048)
                except ValueError:
                    n = 0
                f = parse_qs(self.rfile.read(n).decode('utf-8', 'replace'), keep_blank_values=True)
                xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'Input.SendText',
                                                'params': {'text': (f.get('text') or [''])[0][:200],
                                                           'done': 'done' in f}}))
                self._reply(200, b'ok')

        self.srv = _Server(('0.0.0.0', 0), H)
        url = 'http://%s:%d%s' % (local_ip(), self.srv.server_address[1], secret)
        folder = translate(a.getAddonInfo('profile'))
        os.makedirs(folder, exist_ok=True)
        self.png = os.path.join(folder, 'kb.png')
        make_qr(url, self.png)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.win = xbmcgui.Window(KEYBOARD)
        self.controls = [
            # the keyboard window is 1920x1080; this is the free strip left of the keys (1, q, a, z)
            xbmcgui.ControlLabel(30, 650, 280, 35, 'Type on your phone', font='font12', alignment=2,
                                 textColor='0xFFFFFFFF'),
            xbmcgui.ControlImage(75, 695, 190, 190, self.png),
            xbmcgui.ControlImage(120, 892, 100, 100, translate(a.getAddonInfo('icon')))]    # logo below the code
        self.win.addControls(self.controls)

    def close(self):
        try:
            self.win.removeControls(self.controls)
        except Exception:
            pass
        self.srv.shutdown()
        self.srv.server_close()
        try:
            os.remove(self.png)
        except OSError:
            pass

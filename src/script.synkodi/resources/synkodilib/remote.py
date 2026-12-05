# -*- coding: utf-8 -*-
"""Optional phone remote: a web page with now playing, transport, volume, arrows and "continue watching".

One address behind a long random secret (kept private): scan the QR once, then bookmark the page.
Plain HTTP on the local network, only while the option is on. The commands are a fixed list; there is
no way to run anything else.
"""
import base64
import hmac
import json
import os
import threading
import time
from urllib.parse import quote

import xbmc
import xbmcgui
import xbmcvfs
from xbmcvfs import translatePath as translate

from . import app, vault
from .kodiglue import rpc as _rpc
from .pair import _Server, _Window, _logo_uri, local_ip, make_qr, solid_png
from http.server import BaseHTTPRequestHandler

PORT = 8765
S4ME = 'plugin://plugin.video.s4me/?'
HIT = 'synkodi_remote_seen'     # home-window property: the QR screen (another script) watches it


def rpc(method, **params):
    return _rpc(method, params or None)


INPUTS = {'up': 'Input.Up', 'down': 'Input.Down', 'left': 'Input.Left', 'right': 'Input.Right',
          'select': 'Input.Select', 'back': 'Input.Back', 'home': 'Input.Home', 'menu': 'Input.ContextMenu'}
PLAYER = {'playpause': ('Player.PlayPause', {}), 'stop': ('Player.Stop', {}),
          'fwd': ('Player.Seek', {'value': 'smallforward'}), 'rew': ('Player.Seek', {'value': 'smallbackward'})}
APP = {'mute': ('Application.SetMute', {'mute': 'toggle'}),
       'vol+': ('Application.SetVolume', {'volume': 'increment'}),
       'vol-': ('Application.SetVolume', {'volume': 'decrement'})}
INPROGRESS = {'field': 'inprogress', 'operator': 'true', 'value': ''}
RECENT = {'method': 'lastplayed', 'order': 'descending'}

PAGE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta name=color-scheme content=dark>
<title>Synkodi remote</title>
<style>*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:#0b1220;color:#e8eef7;font-family:system-ui,sans-serif;padding:12px;max-width:30em;margin:auto}
h1{font-size:1.1em;display:flex;align-items:center;gap:.6em;margin:.3em 0 .8em}h1 img{width:34px;height:34px;border-radius:8px}
h1 small{margin-left:auto;color:#8fa3bf;font-weight:400}
.card{background:#131c2e;border:1px solid #22304a;border-radius:16px;padding:12px;margin-bottom:12px}
.now{font-size:1.05em;min-height:1.4em}.bar{height:5px;background:#22304a;border-radius:3px;margin:.6em 0}.bar i{display:block;height:100%;background:#18b8e8;border-radius:3px}
.row{display:flex;gap:8px;margin-top:8px}.row button{flex:1}
button{padding:.9em .4em;font-size:1em;color:#e8eef7;background:#22304a;border:0;border-radius:12px}
select{flex:2;min-width:0;padding:.8em;font-size:1em;color:#e8eef7;background:#0b1220;border:1px solid #2b3c5c;border-radius:12px}
input{flex:2;min-width:0;padding:.8em;font-size:1em;color:#e8eef7;background:#0b1220;border:1px solid #2b3c5c;border-radius:12px}
button{transition:transform .08s,background .15s}button:active{transform:scale(.94);background:#18b8e8;color:#06222d}button.ok{background:#2e8b57}button.bad{background:#b33a3a}button[disabled]{opacity:.6}.big{width:100%;padding:1.1em;font-size:1.1em;font-weight:600;color:#06222d;background:#18b8e8}
.pad{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.pad button{padding:1em}
.list button{width:100%;text-align:left;margin-top:6px;display:flex;justify-content:space-between;gap:8px}.list span{color:#8fa3bf}
.msg{color:#8fa3bf;font-size:.85em;min-height:1.2em;text-align:center}</style>
<body><h1><img src="@@LOGO@@" alt="">Synkodi<small id=dev></small></h1>
<button class=big onclick="go('resume')">&#9654; Resume where I left off</button><div class=msg id=msg></div>
<div class=card><b>Search</b><div class=row><input id=q placeholder="Film or series" autocomplete=off autocapitalize=off>
<button onclick="go('search',$('q').value,'all')">Go</button></div><div class=row><button onclick="go('search',$('q').value,'movie')">Films</button>
<button onclick="go('search',$('q').value,'tvshow')">Series</button><button onclick="go('news',0,'movie')">New films</button>
<button onclick="go('news',0,'tvshow')">New series</button></div></div>
<div class=card><b>Live TV</b><div class=row><input id=ch list=chs placeholder="Channel name" autocomplete=off autocapitalize=off>
<button onclick="go('tv',$('ch').value)">Watch</button></div><datalist id=chs></datalist></div>
<div class=card><b>Apps</b><div class=row><select id=ap></select><button onclick="go('app',$('ap').value)">Open</button></div></div>
<div class=card><div class=now id=now>Nothing playing</div><div class=bar><i id=bar style="width:0"></i></div>
<div class=row><button onclick="go('rew')">&#8634; 30s</button><button onclick="go('playpause')">&#9199;</button>
<button onclick="go('fwd')">30s &#8635;</button><button onclick="go('stop')">&#9209;</button></div>
<div class=row><button onclick="go('vol-')">Vol &minus;</button><button onclick="go('mute')" id=vol>Mute</button><button onclick="go('vol+')">Vol +</button></div></div>
<div class=card><div class=pad><button onclick="go('back')">Back</button><button onclick="go('up')">&#9650;</button><button onclick="go('home')">Home</button>
<button onclick="go('left')">&#9664;</button><button onclick="go('select')">OK</button><button onclick="go('right')">&#9654;</button>
<button onclick="go('menu')">Menu</button><button onclick="go('down')">&#9660;</button><button onclick="go('sync')">Sync</button></div></div>
<div class="card list"><b>Continue watching</b><div id=list></div></div>
<div class=row><button onclick="confirm('Quit Kodi?')&&go('quit')">Quit Kodi</button></div>
<script>var $=function(i){return document.getElementById(i)};
function post(b){return fetch('do',{method:'POST',headers:{'Content-Type':'application/json','X-Synkodi':'1'},body:JSON.stringify(b)}).then(function(r){return r.json()})}
function go(a,id,kind){var b=document.activeElement;if(navigator.vibrate)navigator.vibrate(30);$('msg').textContent='...';
if(b&&b.tagName=='BUTTON')b.disabled=true;
function done(c,m){$('msg').textContent=m;if(b&&b.tagName=='BUTTON'){b.disabled=false;b.classList.add(c);setTimeout(function(){b.classList.remove(c)},600)}}
post({a:a,id:id,kind:kind}).then(function(r){done(r.ok?'ok':'bad',r.ok?'✓':(r.error||'failed'));setTimeout(load,700)}).catch(function(){done('bad','no connection')})}
function load(){if(document.hidden)return;fetch('state').then(function(r){return r.json()}).then(function(s){
$('dev').textContent=s.device;$('now').textContent=s.now||'Nothing playing';$('bar').style.width=(s.percent||0)+'%';
$('vol').textContent=s.muted?'Unmute':'Mute ('+s.volume+')';var l=$('list');l.textContent='';
(s.watching||[]).forEach(function(w){var b=document.createElement('button');b.textContent=w.label;var p=document.createElement('span');p.textContent=w.percent?w.percent+'%':'';b.appendChild(p);b.onclick=function(){go('play',w.id,w.kind)};l.appendChild(b)})}).catch(function(){})}
fetch('channels').then(function(r){return r.json()}).then(function(c){c.forEach(function(n){var o=document.createElement('option');o.value=n;$('chs').appendChild(o)})}).catch(function(){});
fetch('apps').then(function(r){return r.json()}).then(function(c){c.forEach(function(n){var o=document.createElement('option');o.value=n.id;o.textContent=n.name;$('ap').appendChild(o)})}).catch(function(){});
load();setInterval(load,5000);document.addEventListener('visibilitychange',load)</script></html>"""


def _pid():
    players = rpc('Player.GetActivePlayers')
    return players[0]['playerid'] if players else None


def _name(e):
    return '%s S%02dE%02d' % (e.get('showtitle') or e.get('title'), e.get('season', 0), e.get('episode', 0))


def _percent(resume):
    return int(100 * resume['position'] / resume['total']) if resume and resume.get('total') else 0


def s4me_url(**item):
    """A Stream4Me address: the item as JSON, base64, url-quoted (what its Item.tourl() makes)."""
    return S4ME + quote(base64.b64encode(json.dumps(item).encode('utf-8')).decode('ascii'))


def pick_channel(channels, name):
    """The channel whose name is exactly `name`, else the shortest one that contains it (any case)."""
    want = name.strip().lower()
    hits = sorted((c for c in channels if want and want in c['label'].lower()), key=lambda c: len(c['label']))
    exact = [c for c in hits if c['label'].lower() == want]
    return (exact or hits or [None])[0]


def apps():
    """Add-ons that can be started (video plug-ins, programs): [{'id', 'name'}], by name."""
    out = []
    for kind in ('xbmc.addon.video', 'xbmc.python.script'):
        out += rpc('Addons.GetAddons', type=kind, enabled=True, properties=['name']).get('addons', [])
    return sorted(({'id': x['addonid'], 'name': x['name']} for x in out
                   if x['addonid'] not in ('script.synkodi',)), key=lambda x: x['name'].lower())


def channels():
    return rpc('PVR.GetChannels', channelgroupid='alltv').get('channels', [])


def newest_first(items):
    return sorted(items, key=lambda i: i['lastplayed'], reverse=True)


def watching(limit=6):
    """Episodes and films that were stopped halfway, most recent first."""
    props = ['title', 'lastplayed', 'resume', 'file']
    eps = rpc('VideoLibrary.GetEpisodes', properties=props + ['showtitle', 'season', 'episode'], filter=INPROGRESS,
              sort=RECENT, limits={'start': 0, 'end': 30}).get('episodes', [])
    movies = rpc('VideoLibrary.GetMovies', properties=props, filter=INPROGRESS, sort=RECENT,
                 limits={'start': 0, 'end': 30}).get('movies', [])
    # the library may still list files of a removed add-on: they cannot play
    eps, movies = [e for e in eps if xbmcvfs.exists(e['file'])], [m for m in movies if xbmcvfs.exists(m['file'])]
    items = [{'kind': 'episode', 'id': e['episodeid'], 'label': _name(e), 'lastplayed': e['lastplayed'],
              'percent': _percent(e.get('resume'))} for e in eps]
    items += [{'kind': 'movie', 'id': m['movieid'], 'label': m['title'], 'lastplayed': m['lastplayed'],
               'percent': _percent(m.get('resume'))} for m in movies]
    return newest_first(items)[:limit]


def state():
    a = rpc('Application.GetProperties', properties=['volume', 'muted'])
    out = {'device': app.device_name(), 'volume': a['volume'], 'muted': a['muted'], 'now': '', 'percent': 0}
    pid = _pid()
    if pid is not None:
        item = rpc('Player.GetItem', playerid=pid, properties=['title', 'showtitle', 'season', 'episode'])['item']
        p = rpc('Player.GetProperties', playerid=pid, properties=['percentage', 'speed'])
        out['now'] = ('⏸ ' if p['speed'] == 0 else '') + (_name(item) if item.get('showtitle') else item.get('title') or item.get('label', ''))
        out['percent'] = int(p['percentage'])
    out['watching'] = watching()
    return out


def play(kind, item_id):
    key = 'episodeid' if kind == 'episode' else 'movieid'
    rpc('Player.Open', item={key: int(item_id)}, options={'resume': True})


def resume_last():
    """Resume the most recent thing stopped halfway; else start the next unwatched episode of the last show."""
    items = watching(1)
    if items:
        return play(items[0]['kind'], items[0]['id'])
    last = rpc('VideoLibrary.GetEpisodes', properties=['tvshowid', 'file'], sort=RECENT, limits={'start': 0, 'end': 30},
               filter={'field': 'playcount', 'operator': 'greaterthan', 'value': '0'}).get('episodes')
    last = [e for e in last or [] if xbmcvfs.exists(e['file'])]
    nxt = last and rpc('VideoLibrary.GetEpisodes', tvshowid=last[0]['tvshowid'], properties=['file'],
                       sort={'method': 'episode', 'order': 'ascending'}, limits={'start': 0, 'end': 1},
                       filter={'field': 'playcount', 'operator': 'is', 'value': '0'}).get('episodes')
    if not nxt:
        raise RuntimeError('nothing to resume')
    play('episode', nxt[0]['episodeid'])


def do(body):
    a = body.get('a')
    if a in INPUTS:
        rpc(INPUTS[a])
    elif a in APP:
        rpc(APP[a][0], **APP[a][1])
    elif a in PLAYER:
        pid = _pid()
        if pid is not None:
            rpc(PLAYER[a][0], playerid=pid, **PLAYER[a][1])
    elif a == 'resume':
        resume_last()
    elif a == 'play' and body.get('kind') in ('episode', 'movie'):
        play(body['kind'], body['id'])
    elif a == 'search':
        text = str(body.get('id') or '').strip()[:120]
        mode = body.get('kind') if body.get('kind') in ('all', 'movie', 'tvshow') else 'all'
        if not text:
            raise ValueError('type what to search')
        xbmc.executebuiltin('RunPlugin("%s")' % s4me_url(channel='globalsearch', action='Search', text=text,
                                                         mode=mode, folder=False))
    elif a == 'news' and body.get('kind') in ('movie', 'tvshow'):
        movie = body['kind'] == 'movie'
        xbmc.executebuiltin('ActivateWindow(videos,"%s",return)' % s4me_url(
            channel='news', action='novedades', contentType=body['kind'], extra='peliculas' if movie else 'series'))
    elif a == 'tv':
        c = pick_channel(channels(), str(body.get('id') or ''))
        if not c:
            raise ValueError('channel not found')
        rpc('Player.Open', item={'channelid': c['channelid']})
    elif a == 'app':
        if body.get('id') not in [x['id'] for x in apps()]:
            raise ValueError('unknown app')
        rpc('Addons.ExecuteAddon', addonid=body['id'])
    elif a == 'sync':
        xbmc.executebuiltin('RunScript(script.synkodi,sync)')
    elif a == 'quit':
        rpc('Application.Quit')
    else:
        raise ValueError('unknown action')


class Remote(object):
    def __init__(self):
        addon = app.addon()
        prefix = '/' + vault.secret(addon, 'remote_secret')
        page = PAGE.replace('@@LOGO@@', _logo_uri(addon)).encode('utf-8')

        class H(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype='application/json'):
                self.send_response(code)
                self.send_header('Content-Type', ctype + '; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Content-Security-Policy', "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                                 "script-src 'unsafe-inline'; connect-src 'self'")
                self.end_headers()
                self.wfile.write(body)

            def _route(self):
                """the part of the path after the secret, or None"""
                p = self.path.split('?')[0]
                head = p[:len(prefix)].encode('utf-8', 'replace')
                if not hmac.compare_digest(head, prefix.encode('utf-8')):
                    return None
                return p[len(prefix):].lstrip('/')

            def do_GET(self):
                r = self._route()
                try:
                    if r == '':
                        xbmcgui.Window(10000).setProperty(HIT, str(time.time()))
                        self._send(200, page, 'text/html')
                    elif r == 'channels':
                        self._send(200, json.dumps(sorted(c['label'] for c in channels())).encode('utf-8'))
                    elif r == 'apps':
                        self._send(200, json.dumps(apps()).encode('utf-8'))
                    elif r == 'state':
                        self._send(200, json.dumps(state()).encode('utf-8'))
                    else:
                        self._send(404, b'{}')
                except Exception as e:
                    self._send(500, json.dumps({'error': str(e)}).encode('utf-8'))

            def do_POST(self):
                if self._route() != 'do' or self.headers.get('X-Synkodi') != '1':
                    return self._send(404, b'{}')
                try:
                    n = min(int(self.headers.get('Content-Length') or 0), 1024)
                    do(json.loads(self.rfile.read(n).decode('utf-8')))
                    self._send(200, b'{"ok":true}')
                except Exception as e:
                    self._send(200, json.dumps({'ok': False, 'error': str(e)}).encode('utf-8'))

        self.url = 'http://%s:%d%s/' % (local_ip(), PORT, prefix)
        self.srv = _Server(('0.0.0.0', PORT), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def show_qr():
    """Show the QR of the (permanent) remote address; Back closes it."""
    a = app.addon()
    if not a.getSettingBool('web_remote'):
        xbmcgui.Dialog().ok('Synkodi', 'Turn on "Phone remote" in the Synkodi settings (Tools) first.')
        return
    url = 'http://%s:%d/%s/' % (local_ip(), PORT, vault.secret(a, 'remote_secret'))
    folder = translate(a.getAddonInfo('profile'))
    os.makedirs(folder, exist_ok=True)
    png, bg = os.path.join(folder, 'remote.png'), os.path.join(folder, 'remote_bg.png')
    make_qr(url, png)
    solid_png(bg)
    win = _Window(png, url, bg, translate(a.getAddonInfo('icon')))
    win.show()
    mon, start = xbmc.Monitor(), time.time()
    end = start + 300
    try:
        # closes by itself once the phone has opened the page
        while (not win.cancelled and time.time() < end and not mon.waitForAbort(0.3)
               and float(xbmcgui.Window(10000).getProperty(HIT) or 0) < start):
            pass
    finally:
        win.close()
        for f in (png, bg):
            try:
                os.remove(f)
            except OSError:
                pass

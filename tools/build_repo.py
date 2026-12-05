#!/usr/bin/env python3
"""Genera il repository Kodi in docs/ (servito da GitHub Pages).

- zippa ogni addon in src/<id>/ -> docs/<id>/<id>-<versione>.zip (+ .md5)
- ri-impacchetta vendor/S4Me-installer.zip come plugin.video.s4me
- scrive docs/addons.xml, docs/addons.xml.md5 e gli index.html che Kodi
  legge quando aggiungi https://xlocux.github.io/synkodi/ come sorgente.
Uso: python3 tools/build_repo.py [--offline]
  (senza --offline scarica prima l'ultimo installer ufficiale di Stream4Me)
"""
import hashlib
import io
import os
import re
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src')
OUT = os.path.join(ROOT, 'docs')
VENDOR_S4ME = os.path.join(ROOT, 'vendor', 'S4Me-installer.zip')
UPSTREAM_S4ME = 'https://stream4me.github.io/repo/S4Me-installer.zip'
FIXED_DATE = (2025, 1, 1, 0, 0, 0)  # zip riproducibili


def md5(data):
    return hashlib.md5(data).hexdigest()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def addon_info(xml_bytes):
    root = ET.fromstring(xml_bytes)
    return root.get('id'), root.get('version')


def zip_files(addon_id, files):
    """files: lista di (percorso relativo, bytes)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel, data in sorted(files):
            info = zipfile.ZipInfo('%s/%s' % (addon_id, rel), FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # uguale su Windows e Linux: zip identici byte per byte
            z.writestr(info, data)
    return buf.getvalue()


def from_folder(path):
    files = []
    for base, _dirs, names in os.walk(path):
        for n in names:
            if n.endswith(('.pyc', '.pyo')) or n.startswith('.'):
                continue
            full = os.path.join(base, n)
            with open(full, 'rb') as f:
                files.append((os.path.relpath(full, path).replace(os.sep, '/'), f.read()))
    return files


def from_vendor_zip(path):
    files = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = info.filename.split('/', 1)[1]  # toglie la cartella "S4Me-installer/"
            files.append((rel, z.read(info)))
    return files


def strip_decl(xml_bytes):
    text = xml_bytes.decode('utf-8-sig')
    return re.sub(r'^\s*<\?xml[^>]*\?>\s*', '', text).strip()


def index_html(title, links):
    items = '\n'.join('<li><a href="%s">%s</a></li>' % (l, l) for l in links)
    return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>%s</title></head>'
            '<body><h1>%s</h1><ul>\n%s\n</ul></body></html>\n' % (title, title, items)).encode()


def refresh_vendor():
    """Scarica l'ultimo installer ufficiale di Stream4Me; se non riesce usa la copia in vendor/."""
    try:
        req = urllib.request.Request(UPSTREAM_S4ME, headers={'User-Agent': 'synkodi-build'})
        data = urllib.request.urlopen(req, timeout=60).read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            assert z.testzip() is None
            assert 'S4Me-installer/addon.xml' in names and 'S4Me-installer/default.py' in names
        old = open(VENDOR_S4ME, 'rb').read() if os.path.isfile(VENDOR_S4ME) else b''
        if data != old:
            write(VENDOR_S4ME, data)
            print('  installer Stream4Me aggiornato da %s' % UPSTREAM_S4ME)
        else:
            print('  installer Stream4Me gia aggiornato')
    except Exception as e:  # offline o sito giu': si usa la copia locale
        print('  ATTENZIONE: installer non aggiornabile (%s), uso vendor/' % e)


def main():
    if '--offline' not in sys.argv:
        refresh_vendor()
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    packages = [from_folder(os.path.join(SRC, d)) for d in sorted(os.listdir(SRC))]
    packages.append(from_vendor_zip(VENDOR_S4ME))

    addon_xmls = []
    root_links = []
    for files in packages:
        xml = dict(files)['addon.xml']
        addon_id, version = addon_info(xml)
        data = zip_files(addon_id, files)
        name = '%s-%s.zip' % (addon_id, version)
        write(os.path.join(OUT, addon_id, name), data)
        write(os.path.join(OUT, addon_id, name + '.md5'), md5(data).encode())
        write(os.path.join(OUT, addon_id, 'index.html'), index_html(addon_id, [name]))
        addon_xmls.append(strip_decl(xml))
        root_links.append(addon_id + '/')
        if addon_id.startswith('repository.'):
            # copia in radice: e' lo zip da scegliere in "Installa da file zip"
            write(os.path.join(OUT, name), data)
            root_links.insert(0, name)
        print('  %s %s' % (addon_id, version))

    addons = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n'
              + '\n'.join(addon_xmls) + '\n</addons>\n').encode()
    ET.fromstring(addons)  # verifica che sia XML valido
    write(os.path.join(OUT, 'addons.xml'), addons)
    write(os.path.join(OUT, 'addons.xml.md5'), md5(addons).encode())
    write(os.path.join(OUT, 'index.html'), index_html('Synkodi', root_links))
    write(os.path.join(OUT, '.nojekyll'), b'')
    print('Repository generato in docs/')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Builds the Kodi repository in docs/ (served by GitHub Pages).

- zips every add-on in src/<id>/ -> docs/<id>/<id>-<version>.zip (+ .md5)
- repackages vendor/S4Me-installer.zip as plugin.video.s4me
- writes docs/addons.xml, docs/addons.xml.md5 and the index.html files that Kodi
  reads when you add https://xlocux.github.io/synkodi/ as a source.
Usage: python3 tools/build_repo.py [--offline]
  (without --offline it first downloads the latest official Stream4Me installer)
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
FIXED_DATE = (2025, 1, 1, 0, 0, 0)  # reproducible zips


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
    """files: list of (relative path, bytes)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel, data in sorted(files):
            info = zipfile.ZipInfo('%s/%s' % (addon_id, rel), FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # same on Windows and Linux: byte-identical zips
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


LITE_ID = 'script.synkodi.lite'
LITE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<addon id="%s" name="Synkodi Lite" version="%s" provider-name="xlocux">
	<requires>
		<import addon="xbmc.python" version="3.0.0"/>
	</requires>
	<extension point="xbmc.python.script" library="default.py">
		<provides>executable</provides>
	</extension>
	<extension point="xbmc.service" library="service.py"/>
	<extension point="xbmc.addon.metadata">
		<summary lang="en_GB">Sync favourites and resume points between your devices, plus a phone remote and phone keyboard</summary>
		<description lang="en_GB">The reduced Synkodi: it installs nothing else. Sync favourites, add-on data and resume points between your devices through a private GitHub repository, enter the token from your phone with a QR code, control Kodi from your phone, type on the keyboard from your phone, and clean up temporary files.</description>
		<platform>all</platform>
		<license>GPL-3.0-or-later</license>
		<source>https://github.com/xlocux/synkodi</source>
		<assets>
			<icon>icon.png</icon>
		</assets>
	</extension>
</addon>
"""
LITE_SETUP = b"""# -*- coding: utf-8 -*-
# Synkodi Lite installs nothing: no first-run setup, no add-on list.
ADDONS = []


def first_run_setup(force=False):
    return
"""


def lite_files(files, version):
    """The reduced add-on, made from the same sources: no dependencies, no installer."""
    out = []
    for rel, data in files:
        if rel == 'addon.xml':
            data = (LITE_XML % (LITE_ID, version)).encode('utf-8')
        elif rel == 'resources/synkodilib/setup.py':
            data = LITE_SETUP
        elif rel.endswith(('.py', '.xml', '.po')):
            text = data.decode('utf-8').replace('script.synkodi', LITE_ID)
            if rel.endswith('remote.py'):
                text = text.replace('PORT = 8765', 'PORT = 8766')      # can sit next to the full add-on
            if rel == 'default.py':
                text = ''.join(l for l in text.splitlines(True) if 'Add-on status / reinstall' not in l)
            data = text.encode('utf-8')
        out.append((rel, data))
    return out


def from_vendor_zip(path):
    files = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = info.filename.split('/', 1)[1]  # strip the "S4Me-installer/" folder
            files.append((rel, z.read(info)))
    return files


def strip_decl(xml_bytes):
    text = xml_bytes.decode('utf-8-sig')
    return re.sub(r'^\s*<\?xml[^>]*\?>\s*', '', text).strip()


def index_html(title, links):
    items = '\n'.join('<li><a href="%s">%s</a></li>' % (l, l) for l in links)
    return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>%s</title></head>'
            '<body><h1>%s</h1><ul>\n%s\n</ul></body></html>\n' % (title, title, items)).encode()


def home_html(links):
    """The public page: tools/site.html with the file links (Kodi's file manager reads them too)."""
    page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site.html'), encoding='utf-8').read()
    zipname = next(l for l in links if l.endswith('.zip'))
    items = '\n'.join('<li><a href="%s">%s</a></li>' % (l, l) for l in links)
    return page.replace('@@ZIP@@', '<code>%s</code>' % zipname).replace('@@LINKS@@', items).encode('utf-8')


def refresh_vendor():
    """Download the latest official Stream4Me installer; fall back to the copy in vendor/."""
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
            print('  Stream4Me installer updated from %s (sha256 %s): check the diff before publishing'
                  % (UPSTREAM_S4ME, hashlib.sha256(data).hexdigest()))
        else:
            print('  Stream4Me installer already up to date')
    except Exception as e:  # offline or site down: use the local copy
        print('  WARNING: cannot update the installer (%s), using vendor/' % e)


def main():
    if '--offline' not in sys.argv:
        refresh_vendor()
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    packages = [from_folder(os.path.join(SRC, d)) for d in sorted(os.listdir(SRC))]
    full = next(p for p in packages if addon_info(dict(p)['addon.xml'])[0] == 'script.synkodi')
    packages.append(lite_files(full, addon_info(dict(full)['addon.xml'])[1]))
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
        if 'icon.png' in dict(files):
            write(os.path.join(OUT, addon_id, 'icon.png'), dict(files)['icon.png'])
        addon_xmls.append(strip_decl(xml))
        root_links.append(addon_id + '/')
        if addon_id.startswith('repository.'):
            # copy at the root: it is the zip to pick in "Install from zip file"
            write(os.path.join(OUT, name), data)
            root_links.insert(0, name)
        print('  %s %s' % (addon_id, version))

    addons = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n'
              + '\n'.join(addon_xmls) + '\n</addons>\n').encode()
    ET.fromstring(addons)  # check that it is valid XML
    write(os.path.join(OUT, 'addons.xml'), addons)
    write(os.path.join(OUT, 'addons.xml.md5'), md5(addons).encode())
    write(os.path.join(OUT, 'index.html'), home_html(root_links))
    img = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'site', 'img')
    for name in sorted(os.listdir(img)) if os.path.isdir(img) else []:
        write(os.path.join(OUT, 'img', name), open(os.path.join(img, name), 'rb').read())
    write(os.path.join(OUT, '.nojekyll'), b'')
    write(os.path.join(OUT, 'CNAME'), b'synkodi.locu.uk')
    print('Repository generated in docs/')


if __name__ == '__main__':
    main()

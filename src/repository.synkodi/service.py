# -*- coding: utf-8 -*-
"""One-zip install: once this repository is installed, install Synkodi (and so Stream4Me + World Live TV)."""
import xbmc

monitor = xbmc.Monitor()
for _ in range(30):                     # the repository index may take a while to be fetched
    if xbmc.getCondVisibility('System.HasAddon(script.synkodi)') or monitor.waitForAbort(10):
        break
    xbmc.executebuiltin('InstallAddon(script.synkodi)', True)

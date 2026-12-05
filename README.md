# Synkodi

Repository Kodi personale che installa **in un colpo solo**:

- **Stream4Me** (`plugin.video.s4me`), mirror dell'installer ufficiale di
  https://stream4me.github.io: al primo avvio scarica da solo l'addon completo dal ramo `stable` e poi si aggiorna da solo.
- **World Live TV Helper** (`plugin.video.wltvhelper`): canali TV, EPG e loghi. Non è copiato qui:
  il repository Synkodi punta direttamente al repo ufficiale WorldLiveTV, quindi gli aggiornamenti arrivano dalla fonte.
- Le dipendenze (`script.module.requests`, `inputstreamhelper`, `routing`, ...) arrivano dal repo ufficiale di Kodi.

Testato come struttura per Kodi 19+ (Python 3), pensato per Kodi 22 su Firestick.

## Installazione sulla Firestick (una volta sola)

1. **Impostazioni → Sistema → Add-on → Sorgenti sconosciute: ON** (conferma l'avviso).
2. **Impostazioni → File manager → Aggiungi sorgente → `<Nessuno>`**, scrivi
   `https://xlocux.github.io/synkodi/` e chiamala `synkodi`.
3. **Add-on → Installa da file zip → synkodi → `repository.synkodi-1.0.0.zip`**.
4. **Add-on → Installa da repository → Synkodi Repository → Add-on programmi → Synkodi Installer → Installa**.
   Kodi mostra la lista degli addon che installerà insieme (Stream4Me, World Live TV Helper, dipendenze): conferma con OK.
5. Dopo ~15 secondi parte la configurazione iniziale di Stream4Me. Al riavvio successivo di Kodi tutto è pronto.

Da **Add-on programmi → Synkodi Installer** puoi vedere lo stato degli addon e rilanciare la configurazione.

## Struttura

```
src/repository.synkodi/   repository addon (2 sorgenti: Synkodi + WorldLiveTV ufficiale)
src/script.synkodi/       meta-addon: dipende da Stream4Me e WLTV Helper, configurazione al primo avvio
vendor/S4Me-installer.zip installer ufficiale Stream4Me (GPL v3), ri-impacchettato come plugin.video.s4me
tools/build_repo.py       genera docs/ (addons.xml, zip, md5, index.html)
docs/                     quello che serve GitHub Pages (https://xlocux.github.io/synkodi/)
```

Per pubblicare una modifica: cambia `version` nell'`addon.xml`, lancia `python3 tools/build_repo.py`, fai commit e push.

## Sincronizzazione tra Firestick (v1.1)

Synkodi tiene allineate piu' Firestick usando un **repo GitHub privato** (`xlocux/synkodi-config`, da creare vuoto):

| Cosa | Come |
|---|---|
| Preferiti Kodi | letti/scritti via JSON-RPC, merge a 3 vie (aggiunte e rimozioni di entrambe le Firestick) |
| Serie/film di Stream4Me | cartella `videolibrary` (`.strm`, `.nfo`, `.json`) di `addon_data/plugin.video.s4me` |
| Visti / punti di ripresa | tabella `viewed` di `db.sqlite` di Stream4Me, esportata come `s4me/viewed.json`, merge per chiave (vale la visione piu' avanzata) |
| Impostazioni addon, `sources.xml` | file sotto `special://profile/` come da `synkodi.json` (se due Firestick cambiano lo stesso file vince il remoto, la copia locale va in `addon_data/script.synkodi/conflicts/`) |

Il token e la chiave AI stanno in `addon_data/script.synkodi/` e **non vengono mai sincronizzati**.

### Setup
1. Su GitHub: crea il repo privato `synkodi-config` e un **fine-grained token** con permesso *Contents: Read and write* solo su quel repo.
2. Su ogni Firestick: **Synkodi Installer -> Configura**: repo `xlocux/synkodi-config`, token, nome dispositivo.
3. Prima Firestick: **Sincronizza ora** (crea il manifest e carica tutto). Le altre: **Solo ricevi** la prima volta, poi automatico (all'avvio e ogni N minuti).

Dopo aver ricevuto impostazioni/addon_data conviene riavviare Kodi. Per cambiare cosa si sincronizza modifica `synkodi.json` nel repo di config (esempio in `config-repo-template/`).

## Assistente AI

**Synkodi Installer -> Assistente AI**: chat testuale che conosce preferiti e titoli in videoteca. Usa un endpoint compatibile OpenAI: predefinito l'**API ufficiale DeepSeek** (`https://api.deepseek.com`, modello `deepseek-chat`) con la tua chiave personale. Non usa la chat web ne' aggira protezioni.

## Test

`python tests/test_sync.py` (motore di sync con GitHub finto e due Firestick simulate).

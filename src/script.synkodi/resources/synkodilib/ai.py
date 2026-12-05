# -*- coding: utf-8 -*-
"""Assistente AI: client per qualunque endpoint compatibile OpenAI /chat/completions.

Predefinito: API ufficiale DeepSeek (https://api.deepseek.com, modello deepseek-chat),
con chiave personale. Cambiando url/modello nelle impostazioni funziona anche con
altri provider compatibili.
"""
import json
import ssl
import urllib.error
import urllib.request

SYSTEM = ('Sei l\'assistente di una Firestick con Kodi. Rispondi in italiano, in modo breve '
          '(poche righe, niente markdown: il testo e\' mostrato a TV). Aiuti a scegliere '
          'cosa guardare, a ricordare trame e a trovare serie e film simili. '
          'Non inventare titoli: se non sei sicuro, dillo.')


class AIError(Exception):
    pass


class Chat(object):
    def __init__(self, base_url, api_key, model, cafile=None, timeout=90, context=''):
        self.url = base_url.rstrip('/') + '/chat/completions'
        self.key = api_key.strip()
        self.model = model.strip()
        self.timeout = timeout
        self.ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
        system = SYSTEM + (('\n\nContesto dell\'utente:\n' + context) if context else '')
        self.messages = [{'role': 'system', 'content': system}]

    def ask(self, text):
        if not self.key:
            raise AIError('Chiave API mancante: inseriscila nelle impostazioni di Synkodi')
        self.messages.append({'role': 'user', 'content': text})
        body = json.dumps({'model': self.model, 'messages': self.messages,
                           'stream': False, 'temperature': 0.7}).encode('utf-8')
        req = urllib.request.Request(self.url, data=body, method='POST')
        req.add_header('Content-Type', 'application/json')
        req.add_header('Authorization', 'Bearer ' + self.key)
        req.add_header('User-Agent', 'synkodi')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
                data = json.loads(r.read().decode('utf-8'))
            answer = data['choices'][0]['message']['content'].strip()
        except urllib.error.HTTPError as e:
            self.messages.pop()
            raise AIError('HTTP %s%s' % (e.code, ' (chiave non valida?)' if e.code == 401 else ''))
        except Exception as e:
            self.messages.pop()
            raise AIError(str(e))
        self.messages.append({'role': 'assistant', 'content': answer})
        return answer


def build_context(favourites, viewed_titles):
    lines = []
    if favourites:
        lines.append('Preferiti Kodi: ' + ', '.join(f.get('title', '') for f in favourites[:40]))
    if viewed_titles:
        lines.append('Nella videoteca: ' + ', '.join(viewed_titles[:80]))
    return '\n'.join(lines)

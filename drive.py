"""Acesso à pasta do agendador no Google Drive (usado pelo robô na nuvem).

Usa uma conta de serviço do Google. A pasta "AGENDADOR INSTAGRAM" precisa estar
compartilhada como Editor com o e-mail dessa conta de serviço.

Conta de serviço não tem espaço próprio no Drive, então ela NÃO cria arquivos:
só lê e atualiza o conteúdo de arquivos que o painel local já criou
(nuvem/resultados.json e nuvem/estado.json).
"""
import json
import os

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
PASTA_MIME = "application/vnd.google-apps.folder"


class ErroDrive(Exception):
    pass


class Drive:
    def __init__(self, pasta_id=None, credenciais_json=None):
        info = json.loads(credenciais_json or os.environ["GOOGLE_SERVICE_ACCOUNT"])
        cred = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/drive"])
        self.s = AuthorizedSession(cred)
        self.raiz = pasta_id or os.environ["DRIVE_PASTA_ID"]
        self._cache = {}

    def _get(self, url, **params):
        r = self.s.get(url, params=params, timeout=120)
        if r.status_code >= 400:
            raise ErroDrive(f"Drive HTTP {r.status_code}: {r.text[:300]}")
        return r

    def _filho(self, pai, nome):
        chave = (pai, nome)
        if chave in self._cache:
            return self._cache[chave]
        nome_q = nome.replace("\\", "\\\\").replace("'", "\\'")
        dados = self._get(
            API,
            q=f"'{pai}' in parents and name = '{nome_q}' and trashed = false",
            fields="files(id,name,mimeType,modifiedTime)",
            supportsAllDrives="true", includeItemsFromAllDrives="true",
        ).json()
        arquivos = dados.get("files", [])
        item = arquivos[0] if arquivos else None
        if item:
            self._cache[chave] = item
        return item

    def achar(self, caminho):
        """Devolve o item do Drive em 'a/b/c.ext' (relativo à pasta raiz) ou None."""
        atual = self.raiz
        item = None
        for parte in [p for p in caminho.replace("\\", "/").split("/") if p]:
            item = self._filho(atual, parte)
            if not item:
                return None
            atual = item["id"]
        return item

    def baixar(self, caminho, destino):
        item = self.achar(caminho)
        if not item:
            return False
        with self.s.get(f"{API}/{item['id']}", params={"alt": "media", "supportsAllDrives": "true"},
                        stream=True, timeout=600) as r:
            if r.status_code >= 400:
                raise ErroDrive(f"Drive HTTP {r.status_code} ao baixar {caminho}")
            with open(destino, "wb") as f:
                for bloco in r.iter_content(1024 * 1024):
                    f.write(bloco)
        return True

    def ler_json(self, caminho, padrao=None):
        item = self.achar(caminho)
        if not item:
            return padrao
        texto = self._get(f"{API}/{item['id']}", alt="media", supportsAllDrives="true").text
        texto = texto.lstrip("﻿").strip()
        return json.loads(texto) if texto else padrao

    def gravar_json(self, caminho, dados):
        """Atualiza um arquivo que já existe no Drive (a conta de serviço não cria arquivos)."""
        item = self.achar(caminho)
        if not item:
            raise ErroDrive(
                f"O arquivo {caminho} não existe no Drive. Abra o painel local com o "
                "modo nuvem ligado para ele ser criado.")
        corpo = json.dumps(dados, ensure_ascii=False, indent=1).encode("utf-8")
        r = self.s.patch(f"{UPLOAD}/{item['id']}",
                         params={"uploadType": "media", "supportsAllDrives": "true"},
                         data=corpo, headers={"Content-Type": "application/json"}, timeout=120)
        if r.status_code >= 400:
            raise ErroDrive(f"Drive HTTP {r.status_code} ao gravar {caminho}: {r.text[:300]}")

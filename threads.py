"""Cliente da API oficial do Threads.

Documentação: https://developers.facebook.com/docs/threads/posts
"""
import os
import time
from datetime import datetime, timedelta

import requests

import db
import rede

BASE = "https://graph.threads.net"
LIMITE_TEXTO = 500


class ErroThreads(Exception):
    pass


def token():
    return db.get_config("th_token") or os.getenv("THREADS_ACCESS_TOKEN", "").strip()


def _req(metodo, caminho, **params):
    tk = token()
    if not tk:
        raise ErroThreads("Token do Threads não configurado (veja Configurações).")
    params["access_token"] = tk
    url = f"{BASE}/v1.0/{caminho.lstrip('/')}"
    r = rede.chamar(metodo, url, params, ErroThreads, "Threads")
    try:
        dados = r.json()
    except ValueError:
        raise ErroThreads(f"Resposta inesperada do Threads (HTTP {r.status_code}).")
    if "error" in dados:
        e = dados["error"]
        msg = e.get("error_user_msg") or e.get("message") or str(e)
        raise ErroThreads(f"{msg} (código {e.get('code')}/{e.get('error_subcode', '-')})")
    return dados


def conta():
    dados = _req("GET", "me", fields="id,username,threads_profile_picture_url")
    db.set_config("th_user_id", str(dados["id"]))
    db.set_config("th_username", dados.get("username", ""))
    return dados


def user_id():
    return db.get_config("th_user_id") or str(conta()["id"])


def cota():
    dados = _req("GET", f"{user_id()}/threads_publishing_limit", fields="quota_usage,config")
    item = (dados.get("data") or [{}])[0]
    return {
        "usado": item.get("quota_usage", 0),
        "total": (item.get("config") or {}).get("quota_total", 250),
    }


def renovar_token(forcar=False):
    """Tokens de longa duração valem 60 dias; renovamos a cada 7 dias."""
    ultima = db.get_config("th_token_renovado_em")
    if not forcar:
        if not ultima:
            db.set_config("th_token_renovado_em", datetime.now().isoformat(timespec="seconds"))
            return False
        if datetime.now() - datetime.fromisoformat(ultima) < timedelta(days=7):
            return False
    r = requests.get(
        f"{BASE}/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": token()},
        timeout=60,
    )
    dados = r.json()
    if "error" in dados:
        raise ErroThreads(dados["error"].get("message", "Falha ao renovar token"))
    db.set_config("th_token", dados["access_token"])
    db.set_config("th_token_renovado_em", datetime.now().isoformat(timespec="seconds"))
    expira = datetime.now() + timedelta(seconds=int(dados.get("expires_in", 5184000)))
    db.set_config("th_token_expira_em", expira.isoformat(timespec="seconds"))
    return True


# ------------------------------------------------------------- publicação
def _criar(**params):
    return _req("POST", f"{user_id()}/threads", **params)["id"]


def _aguardar(container_id, log, limite_s=600):
    inicio = time.time()
    while True:
        st = _req("GET", container_id, fields="status,error_message")
        status = st.get("status")
        if status in ("FINISHED", "PUBLISHED"):
            return
        if status in ("ERROR", "EXPIRED"):
            raise ErroThreads(f"Threads recusou a mídia: {st.get('error_message') or status}")
        if time.time() - inicio > limite_s:
            raise ErroThreads("Tempo esgotado esperando o Threads processar a mídia.")
        log(f"Threads: aguardando processamento ({status})…")
        time.sleep(5)


def _midia(url, tipo_midia, **extra):
    if tipo_midia == "video":
        return dict(media_type="VIDEO", video_url=url, **extra)
    return dict(media_type="IMAGE", image_url=url, **extra)


def publicar(texto, midias, log=print):
    """midias: lista de (url_publica, 'imagem'|'video'). Retorna (media_id, permalink)."""
    if len(texto) > LIMITE_TEXTO:
        raise ErroThreads(f"O texto do Threads passou de {LIMITE_TEXTO} caracteres.")
    if not midias:
        cid = _criar(media_type="TEXT", text=texto)
    elif len(midias) == 1:
        url, tm = midias[0]
        cid = _criar(**_midia(url, tm), text=texto)
    else:
        filhos = []
        for i, (url, tm) in enumerate(midias, 1):
            log(f"Threads: enviando item {i}/{len(midias)} do carrossel…")
            fid = _criar(**_midia(url, tm, is_carousel_item="true"))
            _aguardar(fid, log)
            filhos.append(fid)
        cid = _criar(media_type="CAROUSEL", children=",".join(filhos), text=texto)
    _aguardar(cid, log)

    log("Threads: publicando…")
    media_id = _req("POST", f"{user_id()}/threads_publish", creation_id=cid)["id"]
    permalink = None
    try:
        permalink = _req("GET", media_id, fields="permalink").get("permalink")
    except ErroThreads:
        pass
    return media_id, permalink

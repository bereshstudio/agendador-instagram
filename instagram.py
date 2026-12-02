"""Cliente da API oficial do Instagram (Instagram API com Login do Instagram).

Documentação: https://developers.facebook.com/docs/instagram-platform/content-publishing
"""
import os
import time
from datetime import datetime, timedelta

import requests

import db
import rede

BASE = "https://graph.instagram.com"
# Tokens "EAA…" (usuário do sistema, gerados pela configuração de login unificado /
# Login do Facebook para Empresas) usam o graph.facebook.com e não expiram.
BASE_FB = "https://graph.facebook.com"


class ErroInstagram(Exception):
    pass


def token():
    return db.get_config("ig_token") or os.getenv("IG_ACCESS_TOKEN", "").strip()


def token_facebook():
    return token().startswith("EAA")


def _versao():
    base = BASE_FB if token_facebook() else BASE
    v = os.getenv("IG_API_VERSION", "").strip()
    return f"{base}/{v}" if v else base


def _req(metodo, caminho, **params):
    tk = token()
    if not tk:
        raise ErroInstagram("Token do Instagram não configurado (veja Configurações).")
    params["access_token"] = tk
    url = f"{_versao()}/{caminho.lstrip('/')}"
    r = rede.chamar(metodo, url, params, ErroInstagram, "Instagram")
    try:
        dados = r.json()
    except ValueError:
        raise ErroInstagram(f"Resposta inesperada do Instagram (HTTP {r.status_code}).")
    if "error" in dados:
        e = dados["error"]
        msg = e.get("error_user_msg") or e.get("message") or str(e)
        raise ErroInstagram(f"{msg} (código {e.get('code')}/{e.get('error_subcode', '-')})")
    return dados


# ---------------------------------------------------------------- conta
def conta():
    """Dados da conta conectada (e guarda o ID usado na publicação)."""
    campos = "username,name,profile_picture_url,followers_count,media_count"
    if token_facebook():
        dados = _req("GET", ig_user_id(), fields="id," + campos)
        dados["user_id"] = dados.get("id")
    else:
        dados = _req("GET", "me", fields="user_id,account_type," + campos)
        db.set_config("ig_user_id", str(dados.get("user_id") or dados.get("id")))
    db.set_config("ig_username", dados.get("username", ""))
    return dados


def _descobrir_id_facebook():
    """Com token de usuário do sistema, procura a conta do Instagram pelas Páginas."""
    try:
        dados = _req("GET", "me/accounts", fields="instagram_business_account")
    except ErroInstagram:
        dados = {}
    for pagina in dados.get("data", []):
        conta_ig = pagina.get("instagram_business_account")
        if conta_ig:
            return str(conta_ig["id"])
    raise ErroInstagram("Informe o ID da conta do Instagram em Configurações "
                        "(é o número que aparece abaixo do @ no painel da Meta).")


def ig_user_id():
    uid = db.get_config("ig_user_id_manual") or db.get_config("ig_user_id")
    if not uid:
        if token_facebook():
            uid = _descobrir_id_facebook()
            db.set_config("ig_user_id", uid)
        else:
            uid = str(conta().get("user_id"))
    return uid


def cota():
    dados = _req("GET", f"{ig_user_id()}/content_publishing_limit", fields="quota_usage,config")
    item = (dados.get("data") or [{}])[0]
    return {
        "usado": item.get("quota_usage", 0),
        "total": (item.get("config") or {}).get("quota_total", 100),
    }


def renovar_token(forcar=False):
    """Tokens de longa duração valem 60 dias; renovamos a cada 7 dias."""
    if token_facebook():
        if forcar:
            raise ErroInstagram("Este token (usuário do sistema) não expira e não precisa ser renovado.")
        return False
    ultima = db.get_config("ig_token_renovado_em")
    if not forcar:
        if not ultima:
            # Token recém-colado: a Meta só deixa renovar após 24h. Começa a contar agora.
            db.set_config("ig_token_renovado_em", datetime.now().isoformat(timespec="seconds"))
            return False
        if datetime.now() - datetime.fromisoformat(ultima) < timedelta(days=7):
            return False
    r = requests.get(
        f"{BASE}/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token()},
        timeout=60,
    )
    dados = r.json()
    if "error" in dados:
        raise ErroInstagram(dados["error"].get("message", "Falha ao renovar token"))
    db.set_config("ig_token", dados["access_token"])
    db.set_config("ig_token_renovado_em", datetime.now().isoformat(timespec="seconds"))
    expira = datetime.now() + timedelta(seconds=int(dados.get("expires_in", 5184000)))
    db.set_config("ig_token_expira_em", expira.isoformat(timespec="seconds"))
    return True


# ------------------------------------------------------------- publicação
def _criar_container(**params):
    return _req("POST", f"{ig_user_id()}/media", **params)["id"]


def _aguardar(container_id, log, limite_s=600):
    """Vídeos precisam ser processados pelo Instagram antes de publicar."""
    inicio = time.time()
    while True:
        st = _req("GET", container_id, fields="status_code,status")
        codigo = st.get("status_code")
        if codigo == "FINISHED":
            return
        if codigo in ("ERROR", "EXPIRED"):
            raise ErroInstagram(f"Instagram recusou a mídia: {st.get('status', codigo)}")
        if time.time() - inicio > limite_s:
            raise ErroInstagram("Tempo esgotado esperando o Instagram processar o vídeo.")
        log(f"Aguardando processamento ({codigo})…")
        time.sleep(10)


def _item(url, tipo_midia, **extra):
    if tipo_midia == "video":
        return dict(video_url=url, **extra)
    return dict(image_url=url, **extra)


def publicar(tipo, legenda, midias, log=print, capa_url=None):
    """midias: lista de (url_publica, 'imagem'|'video'). capa_url: capa do Reels (opcional).
    Retorna (media_id, permalink)."""
    if tipo == "FEED":
        url, tm = midias[0]
        cid = _criar_container(**_item(url, tm), caption=legenda)
        _aguardar(cid, log)

    elif tipo == "REELS":
        url, _ = midias[0]
        extra = {"cover_url": capa_url} if capa_url else {}
        cid = _criar_container(media_type="REELS", video_url=url, caption=legenda,
                               share_to_feed="true", **extra)
        _aguardar(cid, log)

    elif tipo == "STORIES":
        url, tm = midias[0]
        cid = _criar_container(media_type="STORIES", **_item(url, tm))
        _aguardar(cid, log)

    elif tipo == "CAROUSEL":
        filhos = []
        for i, (url, tm) in enumerate(midias, 1):
            log(f"Enviando item {i}/{len(midias)} do carrossel…")
            extra = {"media_type": "VIDEO"} if tm == "video" else {}
            fid = _criar_container(is_carousel_item="true", **_item(url, tm, **extra))
            _aguardar(fid, log)
            filhos.append(fid)
        cid = _criar_container(media_type="CAROUSEL", children=",".join(filhos), caption=legenda)
        _aguardar(cid, log)
    else:
        raise ErroInstagram(f"Tipo de post desconhecido: {tipo}")

    log("Publicando…")
    media_id = _req("POST", f"{ig_user_id()}/media_publish", creation_id=cid)["id"]
    permalink = None
    try:
        permalink = _req("GET", media_id, fields="permalink").get("permalink")
    except ErroInstagram:
        pass
    return media_id, permalink

"""Envia as mídias para o Cloudinary para gerar a URL pública que o Instagram exige.

O Instagram não aceita upload direto de arquivo do computador: ele baixa a mídia
de uma URL pública. O Cloudinary (plano gratuito) serve de ponte, e o arquivo é
apagado de lá logo depois que o post é publicado.
"""
import hashlib
import os
import time
from pathlib import Path

import requests

import db

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".webm"}
IMAGEM_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif"}


class ErroHospedagem(Exception):
    pass


def tipo_midia(nome):
    return "video" if Path(nome).suffix.lower() in VIDEO_EXT else "imagem"


def credenciais():
    return (
        db.get_config("cloud_name") or os.getenv("CLOUDINARY_CLOUD_NAME", "").strip(),
        db.get_config("cloud_key") or os.getenv("CLOUDINARY_API_KEY", "").strip(),
        db.get_config("cloud_secret") or os.getenv("CLOUDINARY_API_SECRET", "").strip(),
    )


def configurado():
    return all(credenciais())


def _assinar(params, secret):
    base = "&".join(f"{k}={params[k]}" for k in sorted(params))
    return hashlib.sha1((base + secret).encode()).hexdigest()


def enviar(caminho):
    """Retorna (url_publica, tipo_midia, public_id, resource_type)."""
    cloud, key, secret = credenciais()
    if not all((cloud, key, secret)):
        raise ErroHospedagem("Cloudinary não configurado (veja Configurações).")
    caminho = Path(caminho)
    tm = tipo_midia(caminho.name)
    recurso = "video" if tm == "video" else "image"
    params = {"folder": "agendador-instagram", "timestamp": int(time.time())}
    params["signature"] = _assinar(params, secret)
    params["api_key"] = key
    with open(caminho, "rb") as f:
        r = requests.post(
            f"https://api.cloudinary.com/v1_1/{cloud}/{recurso}/upload",
            data=params,
            files={"file": f},
            timeout=600,
        )
    dados = r.json()
    if "error" in dados:
        raise ErroHospedagem(f"Cloudinary: {dados['error'].get('message')}")
    url = dados["secure_url"]
    # Força o formato aceito pelo Instagram (JPEG para imagem, MP4 para vídeo);
    # o Cloudinary converte automaticamente pela extensão da URL.
    url = url.rsplit(".", 1)[0] + (".mp4" if tm == "video" else ".jpg")
    return url, tm, dados["public_id"], recurso


def apagar(public_id, recurso):
    cloud, key, secret = credenciais()
    if not all((cloud, key, secret)):
        return
    params = {"public_id": public_id, "timestamp": int(time.time())}
    params["signature"] = _assinar(params, secret)
    params["api_key"] = key
    try:
        requests.post(
            f"https://api.cloudinary.com/v1_1/{cloud}/{recurso}/destroy",
            data=params, timeout=60,
        )
    except requests.RequestException:
        pass

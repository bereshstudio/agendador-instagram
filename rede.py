"""Chamadas HTTP com novas tentativas em quedas de internet, sem vazar o token."""
import re
import time

import requests

TENTATIVAS = 5
ESPERAS = (3, 8, 15, 30)  # segundos entre tentativas


def ocultar_token(texto):
    return re.sub(r"(access_token=)[^&\s'\"]+", r"\1***", str(texto))


def _descricao(e):
    if isinstance(e, requests.ConnectionError):
        return "sem conexão com a internet ou conexão interrompida"
    if isinstance(e, requests.Timeout):
        return "o servidor demorou demais para responder"
    return type(e).__name__


def chamar(metodo, url, params, classe_erro, nome_rede):
    """Faz GET/POST repetindo em falhas de rede. Erros da API (JSON) não são repetidos."""
    ultimo = None
    for tentativa in range(TENTATIVAS):
        try:
            if metodo == "GET":
                return requests.get(url, params=params, timeout=60)
            return requests.post(url, data=params, timeout=120)
        except requests.RequestException as e:
            ultimo = e
            if tentativa < TENTATIVAS - 1:
                time.sleep(ESPERAS[min(tentativa, len(ESPERAS) - 1)])
    raise classe_erro(
        f"Falha de conexão com o {nome_rede} após {TENTATIVAS} tentativas "
        f"({_descricao(ultimo)}). Confira a internet e clique em “Tentar de novo”."
    ) from None

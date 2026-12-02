"""Modo nuvem: o painel continua no PC, mas quem publica é o GitHub Actions.

A troca de informações acontece pela própria pasta do agendador no Google Drive:

  nuvem/fila.json        PC → nuvem   posts agendados + contas (só o PC escreve)
  nuvem/resultados.json  nuvem → PC   andamento e resultado de cada post (só a nuvem escreve)
  nuvem/estado.json      nuvem → PC   última rodada e tokens renovados (só a nuvem escreve)
  midia/<post>/...       PC → nuvem   as mídias, que já ficam nesta pasta

Cada arquivo tem um único "dono" para o Drive nunca criar conflito de versões.
"""
import json
import os
from datetime import datetime

import db

PASTA = db.BASE_DIR / "nuvem"
FILA = PASTA / "fila.json"
RESULTADOS = PASTA / "resultados.json"
ESTADO = PASTA / "estado.json"

# Configurações que a nuvem precisa para publicar.
CONTAS = ("ig_token", "ig_token_renovado_em", "ig_token_expira_em", "ig_user_id",
          "ig_user_id_manual", "th_token", "th_token_renovado_em", "th_token_expira_em",
          "th_user_id", "cloud_name", "cloud_key", "cloud_secret")
CAMPOS_POST = ("id", "tentativa", "tipo", "legenda", "arquivos", "capa", "agendado_para",
               "threads", "threads_texto", "media_id", "permalink",
               "threads_media_id", "threads_permalink")


def ativo():
    return db.get_config("modo_nuvem") == "1"


def _ler(caminho, padrao):
    try:
        texto = caminho.read_text(encoding="utf-8-sig").strip()
        return json.loads(texto) if texto else padrao
    except (OSError, ValueError):
        return padrao


def _gravar(caminho, dados):
    texto = json.dumps(dados, ensure_ascii=False, indent=1)
    try:
        if caminho.read_text(encoding="utf-8") == texto:
            return False  # nada mudou: não mexe no arquivo para não gerar sincronização à toa
    except OSError:
        pass
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, caminho)
    return True


def preparar():
    """Cria os arquivos de troca. A conta de serviço do Google só consegue atualizar
    arquivos que já existem, por isso o PC cria todos eles."""
    PASTA.mkdir(parents=True, exist_ok=True)
    for arq in (FILA, RESULTADOS, ESTADO):
        if not arq.exists():
            arq.write_text("{}", encoding="utf-8")


def exportar():
    posts = []
    for p in db.listar_posts(status="agendado"):
        posts.append({c: p.get(c) for c in CAMPOS_POST})
    contas = {c: db.get_config(c) or "" for c in CONTAS}
    return _gravar(FILA, {"versao": 1, "contas": contas, "posts": posts})


def desligar():
    """Esvazia a fila para a nuvem não publicar mais nada (o PC volta a publicar)."""
    if PASTA.exists():
        importar()
        _gravar(FILA, {"versao": 1, "contas": {}, "posts": []})


def importar():
    _importar_estado()
    _importar_resultados()


def _importar_estado():
    estado = _ler(ESTADO, {})
    contas = estado.get("contas") or {}
    for rede in ("ig", "th"):
        novo = contas.get(f"{rede}_token_renovado_em") or ""
        atual = db.get_config(f"{rede}_token_renovado_em") or ""
        if contas.get(f"{rede}_token") and novo > atual:
            for sufixo in ("token", "token_renovado_em", "token_expira_em"):
                if contas.get(f"{rede}_{sufixo}"):
                    db.set_config(f"{rede}_{sufixo}", contas[f"{rede}_{sufixo}"])
    for linha in estado.get("log") or []:
        _registrar_log(None, *linha)


def _importar_resultados():
    resultados = (_ler(RESULTADOS, {}) or {}).get("posts") or {}
    for pid_txt, r in resultados.items():
        post = db.obter_post(int(pid_txt))
        if not post or r.get("tentativa") != post["tentativa"]:
            continue
        for linha in r.get("log") or []:
            _registrar_log(post["id"], *linha)
        campos = {k: r[k] for k in ("media_id", "permalink", "threads_media_id", "threads_permalink")
                  if r.get(k) and r.get(k) != post.get(k)}
        status = r.get("status")
        if status == "processando" and post["status"] == "agendado":
            campos["status"] = "processando"
        elif status == "publicado" and post["status"] in ("agendado", "processando"):
            campos.update(status="publicado", erro=None, publicado_em=r.get("publicado_em") or db.agora_txt())
        elif status == "erro" and post["status"] in ("agendado", "processando"):
            campos.update(status="erro", erro=r.get("erro") or "Erro na nuvem.")
        if campos:
            db.atualizar_post(post["id"], **campos)


def _registrar_log(post_id, quando, mensagem):
    """Copia o histórico da nuvem para o painel, sem repetir linhas já trazidas."""
    mensagem = "☁ " + db.ocultar_token(mensagem)
    with db._lock, db.conectar() as con:
        existe = con.execute("SELECT 1 FROM log WHERE post_id IS ? AND quando=? AND mensagem=?",
                             (post_id, quando, mensagem)).fetchone()
        if not existe:
            con.execute("INSERT INTO log (post_id, quando, mensagem) VALUES (?,?,?)",
                        (post_id, quando, mensagem))


def sincronizar():
    preparar()
    importar()
    exportar()


def status():
    estado = _ler(ESTADO, {})
    ultima = estado.get("ultima_execucao")
    return {
        "ultima": datetime.fromisoformat(ultima) if ultima else None,
        "erro": estado.get("erro"),
        "pasta_ok": PASTA.exists(),
    }

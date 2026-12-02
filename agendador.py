"""Robô que roda em segundo plano e publica os posts quando chega a hora."""
import threading
import time
import traceback

import db
import despertador
import hospedagem
import instagram
import nuvem
import threads

INTERVALO_S = 30
_em_execucao = threading.Lock()


def publicar_post(post):
    pid = post["id"]

    def log(msg):
        db.registrar(pid, msg)

    enviados = []
    # Cada rede é controlada separadamente: ao tentar de novo, a que já saiu é pulada.
    falta_ig = not post["media_id"]
    falta_th = bool(post["threads"]) and not post["threads_media_id"]
    try:
        log(f"Iniciando publicação ({db.TIPOS.get(post['tipo'], post['tipo'])}).")
        midias = []
        for nome in post["arquivos"]:
            caminho = db.BASE_DIR / "midia" / str(pid) / nome
            if not caminho.exists():
                raise FileNotFoundError(f"Arquivo não encontrado: {nome}")
            log(f"Enviando {nome} para hospedagem…")
            url, tm, public_id, recurso = hospedagem.enviar(caminho)
            enviados.append((public_id, recurso))
            midias.append((url, tm))

        capa_url = None
        if falta_ig and post["tipo"] == "REELS" and post.get("capa"):
            caminho = db.BASE_DIR / "midia" / str(pid) / post["capa"]
            if caminho.exists():
                log("Enviando a capa do Reels para hospedagem…")
                capa_url, _, public_id, recurso = hospedagem.enviar(caminho)
                enviados.append((public_id, recurso))

        erros = []
        if falta_ig:
            try:
                media_id, permalink = instagram.publicar(post["tipo"], post["legenda"], midias,
                                                         log=log, capa_url=capa_url)
                db.atualizar_post(pid, media_id=media_id, permalink=permalink)
                log(f"Instagram: publicado. {permalink or ''}".strip())
            except Exception as e:  # noqa: BLE001
                erros.append(f"Instagram: {e}")
                log(f"ERRO no Instagram: {e}")
        if falta_th:
            try:
                texto = post["threads_texto"] or post["legenda"]
                th_id, th_link = threads.publicar(texto, midias, log=log)
                db.atualizar_post(pid, threads_media_id=th_id, threads_permalink=th_link)
                log(f"Threads: publicado. {th_link or ''}".strip())
            except Exception as e:  # noqa: BLE001
                erros.append(f"Threads: {e}")
                log(f"ERRO no Threads: {e}")

        if erros:
            db.atualizar_post(pid, status="erro", erro="\n".join(erros))
        else:
            db.atualizar_post(pid, status="publicado", publicado_em=db.agora_txt(), erro=None)
            log("Publicação concluída.")
    except Exception as e:  # noqa: BLE001 — qualquer falha vira status de erro visível
        db.atualizar_post(pid, status="erro", erro=str(e))
        log(f"ERRO: {e}")
        traceback.print_exc()
    finally:
        for public_id, recurso in enviados:
            hospedagem.apagar(public_id, recurso)


def ciclo():
    if not _em_execucao.acquire(blocking=False):
        return
    try:
        if nuvem.ativo():
            # Quem publica é o GitHub Actions: aqui só trocamos arquivos com o Drive.
            nuvem.sincronizar()
            return
        for rede, mod in (("Instagram", instagram), ("Threads", threads)):
            try:
                if mod.token():
                    mod.renovar_token()
            except Exception as e:  # noqa: BLE001
                db.registrar(None, f"Não foi possível renovar o token do {rede}: {e}")
        for post in db.pegar_vencidos():
            publicar_post(post)
    finally:
        _em_execucao.release()


def _loop():
    while True:
        # O despertador roda sempre nesta mesma thread: o "manter acordado" do
        # Windows vale por thread.
        try:
            despertador.sincronizar()
            despertador.manter_acordado()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            ciclo()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(INTERVALO_S)


def iniciar():
    t = threading.Thread(target=_loop, name="agendador", daemon=True)
    t.start()
    return t

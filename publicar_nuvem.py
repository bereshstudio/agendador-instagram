"""Robô da nuvem: roda no GitHub Actions a cada poucos minutos.

1. Lê nuvem/fila.json da pasta do agendador no Google Drive.
2. Para cada post cujo horário já chegou, baixa as mídias do Drive e publica
   (usa exatamente o mesmo código de publicação do painel local).
3. Grava o andamento em nuvem/resultados.json e a "batida" em nuvem/estado.json,
   que o painel local lê para mostrar o status.

Variáveis de ambiente (GitHub > Settings > Secrets and variables > Actions):
  GOOGLE_SERVICE_ACCOUNT  conteúdo do JSON da conta de serviço do Google
  DRIVE_PASTA_ID          ID da pasta "AGENDADOR INSTAGRAM" no Drive
  TZ                      fuso dos horários (o workflow já define America/Sao_Paulo)
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="agendador-"))
os.environ["AGENDADOR_DIR"] = str(TMP)  # precisa vir antes de importar db

import agendador  # noqa: E402
import db  # noqa: E402
import instagram  # noqa: E402
import threads  # noqa: E402
from drive import Drive  # noqa: E402

ESPERA_MIDIA = timedelta(minutes=60)  # tempo para as mídias terminarem de subir ao Drive
MSG_CAIU = ("A execução na nuvem foi interrompida durante a publicação. Confira no "
            "Instagram se o post saiu antes de tentar de novo.")


def agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def mesclar_contas(da_fila, do_estado):
    """Usa o token mais recente: o colado no painel ou o renovado pela nuvem."""
    contas = dict(da_fila or {})
    for rede in ("ig", "th"):
        if (do_estado or {}).get(f"{rede}_token") and \
                (do_estado.get(f"{rede}_token_renovado_em") or "") > (contas.get(f"{rede}_token_renovado_em") or ""):
            for sufixo in ("token", "token_renovado_em", "token_expira_em"):
                contas[f"{rede}_{sufixo}"] = do_estado.get(f"{rede}_{sufixo}", "")
    return contas


class Robo:
    def __init__(self):
        self.drive = Drive()
        self.fila = self.drive.ler_json("nuvem/fila.json")
        if not self.fila or "posts" not in self.fila:
            raise SystemExit("nuvem/fila.json não encontrado ou vazio no Drive. Ligue o modo nuvem "
                             "no painel (Configurações) e espere o Drive sincronizar.")
        self.resultados = self.drive.ler_json("nuvem/resultados.json", {}) or {}
        self.resultados.setdefault("posts", {})
        self.estado = self.drive.ler_json("nuvem/estado.json", {}) or {}
        self.log_geral = []

        db.iniciar()
        for chave, valor in mesclar_contas(self.fila.get("contas"), self.estado.get("contas")).items():
            if valor:
                db.set_config(chave, valor)

    # ----------------------------------------------------------- utilidades
    def salvar_resultados(self):
        self.drive.gravar_json("nuvem/resultados.json", self.resultados)

    def registrar(self, msg):
        print(msg)
        self.log_geral.append([agora(), db.ocultar_token(msg)])

    def precisa_publicar(self, p):
        r = self.resultados["posts"].get(str(p["id"]))
        if not r or (r.get("tentativa") or 0) < p["tentativa"]:
            return True
        return r.get("tentativa") == p["tentativa"] and r.get("status") == "aguardando"

    # ----------------------------------------------------------- execução
    def rodar(self):
        # Rodadas não se sobrepõem (concurrency no workflow): "processando" aqui
        # significa que a rodada anterior caiu no meio. Não repete para não duplicar.
        for r in self.resultados["posts"].values():
            if r.get("status") == "processando":
                r.update(status="erro", erro=MSG_CAIU, atualizado_em=agora())
                r.setdefault("log", []).append([agora(), "ERRO: " + MSG_CAIU])
                self.salvar_resultados()

        for nome, mod in (("Instagram", instagram), ("Threads", threads)):
            try:
                if mod.token() and mod.renovar_token():
                    self.registrar(f"Token do {nome} renovado pela nuvem.")
            except Exception as e:  # noqa: BLE001
                self.registrar(f"Não foi possível renovar o token do {nome}: {e}")

        limite = datetime.now().strftime("%Y-%m-%d %H:%M")
        vencidos = [p for p in self.fila["posts"]
                    if p["agendado_para"] <= limite and self.precisa_publicar(p)]
        vencidos.sort(key=lambda p: p["agendado_para"])
        print(f"{len(self.fila['posts'])} post(s) na fila, {len(vencidos)} para publicar agora.")
        for p in vencidos:
            self.publicar(p)

    def publicar(self, p):
        pid = p["id"]
        chave = str(pid)
        anterior = self.resultados["posts"].get(chave) or {}
        mesma_tentativa = anterior.get("tentativa") == p["tentativa"]
        log = list(anterior.get("log") or []) if mesma_tentativa else []

        # 1. Baixa as mídias do Drive.
        pasta = TMP / "midia" / chave
        pasta.mkdir(parents=True, exist_ok=True)
        faltando = [nome for nome in p["arquivos"]
                    if not self.drive.baixar(f"midia/{chave}/{nome}", pasta / nome)]
        if p.get("capa"):
            self.drive.baixar(f"midia/{chave}/{p['capa']}", pasta / p["capa"])
        if faltando:
            atraso = datetime.now() - datetime.strptime(p["agendado_para"], "%Y-%m-%d %H:%M")
            if atraso < ESPERA_MIDIA:
                if not (mesma_tentativa and anterior.get("status") == "aguardando"):
                    log.append([agora(), "Aguardando as mídias terminarem de subir para o Drive…"])
                self.resultados["posts"][chave] = {
                    "tentativa": p["tentativa"], "status": "aguardando", "log": log,
                    "atualizado_em": agora()}
                self.salvar_resultados()
                print(f"Post {pid}: mídias ainda não estão no Drive ({', '.join(faltando)}).")
                return
            erro = ("Mídias não encontradas na pasta do Drive: " + ", ".join(faltando)
                    + ". Confira se o Google Drive terminou de sincronizar.")
            log.append([agora(), "ERRO: " + erro])
            self.resultados["posts"][chave] = {
                "tentativa": p["tentativa"], "status": "erro", "erro": erro, "log": log,
                "atualizado_em": agora()}
            self.salvar_resultados()
            return

        # 2. Marca "processando" no Drive ANTES de publicar (proteção contra post duplicado).
        self.resultados["posts"][chave] = {
            "tentativa": p["tentativa"], "status": "processando",
            "log": log + [[agora(), "Nuvem: começando a publicar."]], "atualizado_em": agora()}
        self.salvar_resultados()

        # 3. Publica com o mesmo código do painel.
        media_id = p.get("media_id") or anterior.get("media_id")
        th_media_id = p.get("threads_media_id") or anterior.get("threads_media_id")
        with db._lock, db.conectar() as con:
            con.execute("DELETE FROM posts WHERE id=?", (pid,))
            con.execute(
                "INSERT INTO posts (id, tipo, legenda, arquivos, agendado_para, status, criado_em, "
                "threads, threads_texto, media_id, permalink, threads_media_id, threads_permalink, "
                "capa, tentativa) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, p["tipo"], p["legenda"], json.dumps(p["arquivos"]), p["agendado_para"],
                 "processando", agora(), int(p.get("threads") or 0), p.get("threads_texto") or "",
                 media_id, p.get("permalink") or anterior.get("permalink"),
                 th_media_id, p.get("threads_permalink") or anterior.get("threads_permalink"),
                 p.get("capa") or "", p["tentativa"]))
        agendador.publicar_post(db.obter_post(pid))

        # 4. Grava o resultado.
        final = db.obter_post(pid)
        with db.conectar() as con:
            novos = [[r["quando"], r["mensagem"]] for r in con.execute(
                "SELECT quando, mensagem FROM log WHERE post_id=? ORDER BY id", (pid,))]
        self.resultados["posts"][chave] = {
            "tentativa": p["tentativa"], "status": final["status"], "erro": final["erro"],
            "media_id": final["media_id"], "permalink": final["permalink"],
            "threads_media_id": final["threads_media_id"],
            "threads_permalink": final["threads_permalink"],
            "publicado_em": final["publicado_em"], "log": log + novos, "atualizado_em": agora()}
        self.salvar_resultados()
        print(f"Post {pid}: {final['status']}" + (f" — {final['erro']}" if final["erro"] else ""))

    def finalizar(self, erro=None):
        contas = {c: db.get_config(c) or "" for c in (
            "ig_token", "ig_token_renovado_em", "ig_token_expira_em",
            "th_token", "th_token_renovado_em", "th_token_expira_em")}
        self.estado = {
            "ultima_execucao": datetime.now().isoformat(timespec="seconds"),
            "erro": erro,
            "contas": contas,
            "log": ((self.estado.get("log") or []) + self.log_geral)[-30:],
        }
        self.drive.gravar_json("nuvem/estado.json", self.estado)


def main():
    inicio = time.time()
    robo = Robo()
    erro = None
    try:
        robo.rodar()
    except Exception as e:  # noqa: BLE001
        erro = db.ocultar_token(str(e))
        robo.registrar(f"ERRO na rodada da nuvem: {erro}")
        raise
    finally:
        robo.finalizar(erro)
        print(f"Rodada concluída em {time.time() - inicio:.0f}s.")


if __name__ == "__main__":
    sys.exit(main())

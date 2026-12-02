"""Banco de dados local (SQLite) do agendador."""
import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from rede import ocultar_token

# Na nuvem (GitHub Actions) o robô aponta para uma pasta temporária.
BASE_DIR = Path(os.getenv("AGENDADOR_DIR") or Path(__file__).resolve().parent)
DB_PATH = BASE_DIR / "dados" / "agendador.db"
_lock = threading.Lock()

TIPOS = {
    "FEED": "Post (imagem)",
    "CAROUSEL": "Carrossel",
    "REELS": "Reels",
    "STORIES": "Story",
}

STATUS = {
    "rascunho": "Rascunho",
    "agendado": "Agendado",
    "processando": "Publicando…",
    "publicado": "Publicado",
    "erro": "Erro",
}


def conectar():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def iniciar():
    with _lock, conectar() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL,
                legenda TEXT NOT NULL DEFAULT '',
                arquivos TEXT NOT NULL DEFAULT '[]',
                agendado_para TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'agendado',
                erro TEXT,
                media_id TEXT,
                permalink TEXT,
                criado_em TEXT NOT NULL,
                publicado_em TEXT
            );
            CREATE TABLE IF NOT EXISTS config (
                chave TEXT PRIMARY KEY,
                valor TEXT
            );
            CREATE TABLE IF NOT EXISTS log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER,
                quando TEXT NOT NULL,
                mensagem TEXT NOT NULL
            );
            """
        )
        colunas = {r[1] for r in con.execute("PRAGMA table_info(posts)")}
        for nome, definicao in (
            ("threads", "INTEGER NOT NULL DEFAULT 0"),
            ("threads_texto", "TEXT NOT NULL DEFAULT ''"),
            ("threads_media_id", "TEXT"),
            ("threads_permalink", "TEXT"),
            ("capa", "TEXT NOT NULL DEFAULT ''"),
            ("tentativa", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if nome not in colunas:
                con.execute(f"ALTER TABLE posts ADD COLUMN {nome} {definicao}")
        # Limpa tokens que versões antigas deixaram em mensagens de erro.
        for tabela, coluna in (("log", "mensagem"), ("posts", "erro")):
            for rid, texto in con.execute(
                    f"SELECT id, {coluna} FROM {tabela} WHERE {coluna} LIKE '%access_token=%'").fetchall():
                con.execute(f"UPDATE {tabela} SET {coluna}=? WHERE id=?", (ocultar_token(texto), rid))
        # Um post que ficou "publicando" quando o programa foi fechado pode ou não
        # ter saído. Não tentamos de novo sozinhos para não duplicar no Instagram.
        # No modo nuvem quem publica é o GitHub: "publicando" vem de lá e é mantido.
        modo = con.execute("SELECT valor FROM config WHERE chave='modo_nuvem'").fetchone()
        if modo and modo[0] == "1":
            return
        con.execute(
            "UPDATE posts SET status='erro', erro=? WHERE status='processando'",
            ("O programa foi fechado durante a publicação. Confira no Instagram "
             "se o post saiu antes de tentar de novo.",),
        )


def agora_txt():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _linha(row):
    if row is None:
        return None
    d = dict(row)
    d["arquivos"] = json.loads(d["arquivos"] or "[]")
    d["quando"] = datetime.strptime(d["agendado_para"], "%Y-%m-%d %H:%M")
    return d


def listar_posts(status=None, inicio=None, fim=None):
    sql = "SELECT * FROM posts WHERE 1=1"
    args = []
    if status:
        sql += " AND status=?"
        args.append(status)
    if inicio:
        sql += " AND agendado_para>=?"
        args.append(inicio)
    if fim:
        sql += " AND agendado_para<?"
        args.append(fim)
    sql += " ORDER BY agendado_para"
    with conectar() as con:
        return [_linha(r) for r in con.execute(sql, args)]


def obter_post(post_id):
    with conectar() as con:
        return _linha(con.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone())


def criar_post(tipo, legenda, arquivos, agendado_para, status, threads=0, threads_texto=""):
    with _lock, conectar() as con:
        cur = con.execute(
            "INSERT INTO posts (tipo, legenda, arquivos, agendado_para, status, criado_em, "
            "threads, threads_texto) VALUES (?,?,?,?,?,?,?,?)",
            (tipo, legenda, json.dumps(arquivos), agendado_para, status, agora_txt(),
             int(threads), threads_texto),
        )
        return cur.lastrowid


def atualizar_post(post_id, **campos):
    if campos.get("erro"):
        campos["erro"] = ocultar_token(campos["erro"])
    if "arquivos" in campos:
        campos["arquivos"] = json.dumps(campos["arquivos"])
    sets = ", ".join(f"{k}=?" for k in campos)
    with _lock, conectar() as con:
        con.execute(f"UPDATE posts SET {sets} WHERE id=?", (*campos.values(), post_id))


def excluir_post(post_id):
    with _lock, conectar() as con:
        con.execute("DELETE FROM posts WHERE id=?", (post_id,))


def pegar_vencidos():
    """Marca como 'processando' e devolve os posts cujo horário já chegou."""
    agora = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _lock, conectar() as con:
        rows = con.execute(
            "SELECT * FROM posts WHERE status='agendado' AND agendado_para<=? "
            "ORDER BY agendado_para",
            (agora,),
        ).fetchall()
        for r in rows:
            con.execute("UPDATE posts SET status='processando', erro=NULL WHERE id=?", (r["id"],))
        return [_linha(r) for r in rows]


def registrar(post_id, mensagem):
    with _lock, conectar() as con:
        con.execute(
            "INSERT INTO log (post_id, quando, mensagem) VALUES (?,?,?)",
            (post_id, agora_txt(), ocultar_token(mensagem)),
        )


def ultimos_logs(limite=50):
    with conectar() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM log ORDER BY id DESC LIMIT ?", (limite,))]


def get_config(chave, padrao=None):
    with conectar() as con:
        r = con.execute("SELECT valor FROM config WHERE chave=?", (chave,)).fetchone()
        return r["valor"] if r else padrao


def set_config(chave, valor):
    with _lock, conectar() as con:
        con.execute(
            "INSERT INTO config (chave, valor) VALUES (?,?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (chave, valor),
        )

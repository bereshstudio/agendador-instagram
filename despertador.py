"""Acorda o PC da suspensão antes de cada post e o mantém acordado enquanto publica.

- Cria uma tarefa no Agendador de Tarefas do Windows ("Agendador Instagram - Despertar")
  com um gatilho N minutos antes de cada post agendado e a opção "Despertar o computador".
- Enquanto houver post para sair nos próximos minutos (ou publicando), avisa o Windows
  para não voltar a dormir (SetThreadExecutionState).
"""
import ctypes
import subprocess
import sys
from datetime import datetime, timedelta

import db

NOME_TAREFA = "Agendador Instagram - Despertar"
MINUTOS_ANTES = 2
MAX_GATILHOS = 40  # próximos posts; a lista é refeita sempre que algo muda
JANELA_ACORDADO = timedelta(minutes=5)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

WINDOWS = sys.platform == "win32"
_acordado = False


def _powershell(script):
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _modo_nuvem():
    return db.get_config("modo_nuvem") == "1"


def _horarios():
    agora = datetime.now()
    horarios = []
    if _modo_nuvem():
        return horarios  # na nuvem o PC não precisa acordar
    for p in db.listar_posts(status="agendado"):
        h = p["quando"] - timedelta(minutes=MINUTOS_ANTES)
        if h > agora + timedelta(seconds=30):
            horarios.append(h)
    return sorted(set(horarios))[:MAX_GATILHOS]


def sincronizar(forcar=False):
    """Recria a tarefa do Windows se a lista de horários mudou."""
    if not WINDOWS:
        return
    horarios = _horarios()
    assinatura = ",".join(h.strftime("%Y-%m-%d %H:%M") for h in horarios)
    if not forcar and assinatura == db.get_config("despertador_assinatura"):
        return

    if horarios:
        gatilhos = ", ".join(
            f"(New-ScheduledTaskTrigger -Once -At ([datetime]::ParseExact('{h:%Y-%m-%d %H:%M}', "
            f"'yyyy-MM-dd HH:mm', $null)))"
            for h in horarios
        )
        script = (
            "$ErrorActionPreference='Stop';"
            f"$t=@({gatilhos});"
            "$a=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit';"
            "$s=New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5);"
            f"Register-ScheduledTask -TaskName '{NOME_TAREFA}' -Trigger $t -Action $a -Settings $s "
            "-Description 'Acorda o PC para o Agendador Instagram publicar os posts no horário.' -Force | Out-Null"
        )
    else:
        script = (
            f"if (Get-ScheduledTask -TaskName '{NOME_TAREFA}' -ErrorAction SilentlyContinue) "
            f"{{ Unregister-ScheduledTask -TaskName '{NOME_TAREFA}' -Confirm:$false }}"
        )

    try:
        r = _powershell(script)
        ok = r.returncode == 0
        detalhe = (r.stderr or r.stdout).strip().splitlines()[:1]
    except Exception as e:  # noqa: BLE001
        ok, detalhe = False, [str(e)]

    if ok:
        db.set_config("despertador_assinatura", assinatura)
        db.set_config("despertador_status", "ok")
        db.set_config("despertador_proximo", horarios[0].isoformat() if horarios else "")
        db.set_config("despertador_qtd", str(len(horarios)))
    else:
        db.set_config("despertador_status", f"erro: {detalhe[0] if detalhe else 'desconhecido'}")
        db.registrar(None, f"Não foi possível programar o despertar do PC: {detalhe[0] if detalhe else ''}")


def manter_acordado():
    """Impede a suspensão quando há post nos próximos minutos ou publicando."""
    global _acordado
    if not WINDOWS:
        return
    agora = datetime.now()
    precisa = not _modo_nuvem() and bool(db.listar_posts(status="processando")) or any(
        p["quando"] <= agora + JANELA_ACORDADO for p in db.listar_posts(status="agendado")
    )
    if precisa != _acordado:
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if precisa else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
        _acordado = precisa


def status():
    return {
        "windows": WINDOWS,
        "status": db.get_config("despertador_status") or "",
        "proximo": db.get_config("despertador_proximo") or "",
        "qtd": int(db.get_config("despertador_qtd") or 0),
    }

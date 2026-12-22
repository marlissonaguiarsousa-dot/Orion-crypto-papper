import os
import subprocess
import sys
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DB = str(ROOT / "orion_paper.db")
PID_FILE = Path("/tmp/orion-worker.pid")
LOG_FILE = Path("/tmp/orion-worker.log")


def worker_is_running(pid):
    """Confirm the PID belongs to this project's worker, not a reused PID."""
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode()
        return "worker.py" in cmdline
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        return False


def ensure_worker():
    # Keep the dashboard usable when launched manually, without starting a
    # second worker if the devcontainer startup script already launched it.
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text().strip())
            if worker_is_running(pid):
                return
        except ValueError:
            pass
        PID_FILE.unlink(missing_ok=True)

    with open(LOG_FILE, "a", buffering=1) as log:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "worker.py")],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    PID_FILE.write_text(str(proc.pid))


ensure_worker()

st.set_page_config(page_title="ORION v2 — Paper Monitor", layout="wide")
st.title("ORION v2 — monitor de operações simuladas")
st.warning("MODO PAPER: dados públicos da Binance. Sem API keys, sem ordens reais e sem movimentação de dinheiro.")


def load():
    c = sqlite3.connect(DB, timeout=5)
    c.row_factory = sqlite3.Row
    state = c.execute("SELECT * FROM state WHERE id=1").fetchone()
    trades = pd.read_sql_query("SELECT * FROM trades ORDER BY id DESC LIMIT 100", c)
    pos = c.execute("SELECT * FROM position WHERE id=1").fetchone()
    c.close()
    return state, trades, pos


@st.fragment(run_every="15s")
def live_panel():
    try:
        state, trades, pos = load()
    except Exception as e:
        st.info("O motor paper está inicializando. Se persistir, verifique /tmp/orion-worker.log no Codespaces.")
        st.caption(f"Detalhe técnico: {type(e).__name__}: {e}")
        return
    if state is None:
        st.info("Aguardando inicialização do motor paper.")
        return

    status = state["status"] or "Iniciando"
    st.caption(f"Estado: {status} • Última atualização: {state['updated']} (UTC) • Par: BTCUSDT • Candle: 5m")
    cash = float(state["cash"])
    wins = int((trades["pnl"] > 0).sum()) if not trades.empty else 0
    losses = int((trades["pnl"] <= 0).sum()) if not trades.empty else 0

    a, b, c, d = st.columns(4)
    a.metric("Saldo paper livre", f"{cash:.4f} USDT")
    b.metric("Operações fechadas", str(len(trades)))
    c.metric("Vitórias / derrotas", f"{wins} / {losses}")
    d.metric("Posição simulada", "ABERTA" if pos else "Sem posição")

    if pos:
        st.info(
            f"Compra simulada aberta • Entrada: {float(pos['entry']):.2f} "
            f"• Stop: {float(pos['stop']):.2f} • Alvo: {float(pos['target']):.2f} "
            f"• Quantidade: {float(pos['qty']):.8f}"
        )
    else:
        st.caption("Nenhuma posição simulada aberta neste momento. O motor só entra quando os critérios da estratégia forem atendidos.")

    st.subheader("Histórico recente — operações simuladas")
    if trades.empty:
        st.info("Ainda não há operações fechadas na sessão v2. O histórico será preenchido quando houver sinais e saídas.")
    else:
        view = trades[["entry_time", "exit_time", "symbol", "side", "entry", "exit", "qty", "reason", "pnl", "balance"]].copy()
        view.columns = [
            "Entrada (UTC)", "Saída (UTC)", "Par", "Lado", "Preço entrada",
            "Preço saída", "Quantidade", "Motivo", "Resultado líquido (USDT)", "Saldo (USDT)"
        ]
        st.dataframe(view, use_container_width=True, hide_index=True)
        total = float(trades["pnl"].sum())
        st.metric("Resultado líquido das últimas operações exibidas", f"{total:+.4f} USDT")

    st.caption(
        "Atualização do painel a cada 15 segundos enquanto a página estiver aberta. "
        "O motor paper roda no Codespace; o ambiente pode suspender por inatividade "
        "e não equivale a hospedagem 24/7 garantida."
    )


live_panel()

"""
ORION Crypto Paper v1 — Binance public market data, simulation only.
No API keys, no private endpoints, no real orders.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import requests
import numpy as np
import pandas as pd
import streamlit as st
import plotly.graph_objects as go

BINANCE_KLINES_ENDPOINTS = [
    "https://data-api.binance.vision/api/v3/klines",
    "https://api1.binance.com/api/v3/klines",
    "https://api2.binance.com/api/v3/klines",
    "https://api3.binance.com/api/v3/klines",
]

@dataclass
class Config:
    starting_balance: float = 4.5
    risk_per_trade: float = 0.005
    daily_loss_limit: float = 0.02
    fee_rate: float = 0.001
    slippage_rate: float = 0.0005
    reward_risk: float = 1.8
    max_trades_per_day: int = 4

@st.cache_data(ttl=60, show_spinner=False)
def fetch_binance_klines(symbol="BTCUSDT", interval="15m", limit=1000):
    params = {"symbol": symbol, "interval": interval, "limit": int(limit)}
    errors = []
    raw = None
    for endpoint in BINANCE_KLINES_ENDPOINTS:
        try:
            response = requests.get(endpoint, params=params, timeout=15)
            response.raise_for_status()
            candidate = response.json()
            if isinstance(candidate, list) and candidate:
                raw = candidate
                break
            errors.append(f"{endpoint}: resposta sem candles")
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            errors.append(f"{endpoint}: HTTP {status or 'erro de conexão'}")
    if raw is None:
        raise RuntimeError(
            "Não foi possível obter candles em nenhum endpoint público da Binance. "
            "Pode haver bloqueio regional/rede (por exemplo HTTP 451). "
            "Detalhes: " + "; ".join(errors)
        )
    cols = ["open_time","open","high","low","close","volume","close_time",
            "quote_volume","trades","taker_buy_base","taker_buy_quote","ignore"]
    df = pd.DataFrame(raw, columns=cols)
    for col in ["open","high","low","close","volume","close_time"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # Exclude the currently-forming candle; using it would introduce look-ahead
    # and make the latest backtest bar incomplete.
    now_ms = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
    df = df[df["close_time"] < now_ms]
    df["time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df = df.set_index("time")[["open","high","low","close","volume"]]
    return df.dropna().sort_index()

def indicators(df):
    x = df.copy()
    x["ema_fast"] = x.close.ewm(span=20, adjust=False).mean()
    x["ema_slow"] = x.close.ewm(span=50, adjust=False).mean()
    delta = x.close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    x["rsi"] = 100 - (100 / (1 + rs))
    prev_close = x.close.shift(1)
    tr = pd.concat([
        x.high - x.low,
        (x.high - prev_close).abs(),
        (x.low - prev_close).abs()
    ], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    x["vol_ma"] = x.volume.rolling(20).mean()
    # Long-only spot strategy: trend + pullback + momentum/volume confirmation.
    x["long_signal"] = (
        (x.ema_fast > x.ema_slow) &
        (x.close.shift(1) < x.ema_fast.shift(1)) &
        (x.close > x.ema_fast) &
        (x.rsi.between(48, 66)) &
        (x.volume > x.vol_ma)
    )
    return x

def backtest(df, cfg):
    x = indicators(df).dropna().copy()
    cash = float(cfg.starting_balance)
    trades, equity_rows = [], []
    pos = None
    day_key, day_start_equity, day_trades, day_locked = None, cash, 0, False
    current_equity = cash
    for i in range(1, len(x)):
        row, ts = x.iloc[i], x.index[i]
        d = ts.date()
        if d != day_key:
            day_key, day_start_equity, day_trades, day_locked = d, current_equity, 0, False

        # A signal on the previous completed candle is entered at this candle's open.
        if pos is not None:
            exit_px, reason = None, None
            if row.low <= pos["stop"]:
                exit_px, reason = pos["stop"], "STOP"
            elif row.high >= pos["target"]:
                exit_px, reason = pos["target"], "ALVO"
            if exit_px is not None:
                exit_px *= (1 - cfg.slippage_rate)
                gross = (exit_px - pos["entry"]) * pos["qty"]
                exit_fee = exit_px * pos["qty"] * cfg.fee_rate
                # The entry fee was already deducted from cash at entry.
                # Deduct only the exit fee from cash here; include both fees
                # in the trade's reported net PnL.
                pnl_after_exit_fee = gross - exit_fee
                net_trade_pnl = pnl_after_exit_fee - pos["entry_fee"]
                cash += pos["notional"] + pnl_after_exit_fee
                trades.append({
                    "entrada": pos["entry_time"], "saida": ts,
                    "lado": "COMPRA", "preco_entrada": pos["entry"],
                    "preco_saida": exit_px, "quantidade": pos["qty"],
                    "motivo": reason, "resultado_liquido": net_trade_pnl,
                    "saldo": cash
                })
                pos = None

        # Daily loss is measured against total marked-to-market equity, not
        # free cash. Free cash falls when a position is opened and is not a loss.
        marked_unrealized = 0.0
        if pos is not None:
            mark_price = float(row.close)
            marked_unrealized = (
                (mark_price - pos["entry"]) * pos["qty"]
                - mark_price * pos["qty"] * cfg.fee_rate
            )
        current_equity = cash + (pos["notional"] if pos else 0.0) + marked_unrealized
        if current_equity <= day_start_equity * (1 - cfg.daily_loss_limit):
            day_locked = True

        if pos is None and not day_locked and day_trades < cfg.max_trades_per_day:
            if bool(x.long_signal.iloc[i-1]) and row.open > 0 and row.atr > 0:
                entry = float(row.open) * (1 + cfg.slippage_rate)
                stop_dist = max(float(x.atr.iloc[i-1]) * 1.5, entry * 0.001)
                risk_cash = cash * cfg.risk_per_trade
                qty_by_risk = risk_cash / stop_dist
                # Spot only: never borrow or short; position cannot exceed available cash.
                qty_by_cash = cash / (entry * (1 + cfg.fee_rate))
                qty = min(qty_by_risk, qty_by_cash)
                notional = qty * entry
                if qty > 0 and notional >= 1.0:
                    entry_fee = notional * cfg.fee_rate
                    cash -= notional + entry_fee
                    pos = {
                        "entry_time": ts, "entry": entry, "qty": qty,
                        "notional": notional, "entry_fee": entry_fee,
                        "stop": entry - stop_dist,
                        "target": entry + stop_dist * cfg.reward_risk
                    }
                    day_trades += 1

        unrealized = 0.0
        if pos:
            mark_price = float(row.close)
            unrealized = (
                (mark_price - pos["entry"]) * pos["qty"]
                - mark_price * pos["qty"] * cfg.fee_rate
            )
        current_equity = cash + (pos["notional"] if pos else 0.0) + unrealized
        equity_rows.append({"time": ts, "equity": current_equity})

    # Mark any still-open position to market; do not pretend it was closed.
    open_position = None
    if pos:
        last_close = float(x.close.iloc[-1])
        open_position = {
            "entrada": pos["entry_time"], "preco_entrada": pos["entry"],
            "preco_atual": last_close, "quantidade": pos["qty"],
            "resultado_nao_realizado": (
                (last_close - pos["entry"]) * pos["qty"]
                - pos["entry_fee"]
                - last_close * pos["qty"] * cfg.fee_rate
            )
        }
    return pd.DataFrame(trades), pd.DataFrame(equity_rows), open_position

st.set_page_config(page_title="ORION Crypto Paper v1", layout="wide")
st.title("ORION — laboratório cripto (simulação)")
st.warning("MODO PAPER: consulta candles públicos da Binance. Não usa chaves, não envia ordens e não movimenta dinheiro.")
with st.sidebar:
    st.header("Configurações")
    symbol = st.selectbox("Par", ["BTCUSDT", "ETHUSDT", "BNBUSDT"], index=0)
    interval = st.selectbox("Período do candle", ["15m", "5m", "1h"], index=0)
    limit = st.select_slider("Candles históricos", options=[300, 500, 750, 1000], value=1000)
    start_balance = st.number_input("Banca simulada (USDT)", min_value=1.0, max_value=10000.0, value=4.5, step=0.5)
    risk = st.slider("Risco por operação", 0.1, 1.0, 0.5, 0.1) / 100
    daily_loss = st.slider("Limite diário de perda", 0.5, 5.0, 2.0, 0.5) / 100
    if st.button("Atualizar dados"):
        st.cache_data.clear()

cfg = Config(starting_balance=start_balance, risk_per_trade=risk, daily_loss_limit=daily_loss)
try:
    with st.spinner("Buscando candles públicos na Binance..."):
        market = fetch_binance_klines(symbol, interval, limit)
    if len(market) < 100:
        st.error("Histórico insuficiente para calcular os indicadores.")
        st.stop()
    trades, equity, open_pos = backtest(market, cfg)
    final_equity = float(equity.equity.iloc[-1]) if not equity.empty else start_balance
    net = final_equity - start_balance
    win_rate = (trades.resultado_liquido.gt(0).mean() * 100) if len(trades) else 0.0
    peak = equity.equity.cummax()
    drawdown = ((equity.equity - peak) / peak).min() * 100 if len(equity) else 0.0

    a,b,c,d = st.columns(4)
    a.metric("Patrimônio simulado", f"{final_equity:.4f} USDT", f"{net:+.4f}")
    b.metric("Operações fechadas", str(len(trades)))
    c.metric("Taxa de acerto", f"{win_rate:.1f}%")
    d.metric("Drawdown máximo", f"{drawdown:.2f}%")

    st.caption(f"Par: {symbol} • Candle: {interval} • Último candle recebido: {market.index[-1].strftime('%d/%m/%Y %H:%M UTC')} • Dados públicos.")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=market.index, y=market.close, mode="lines", name="Fechamento"))
    fig.add_trace(go.Scatter(x=market.index, y=market.ema_fast if "ema_fast" in market else indicators(market).ema_fast, mode="lines", name="EMA 20"))
    fig.update_layout(title="Preço e EMA 20", xaxis_title="UTC", yaxis_title="Preço")
    st.plotly_chart(fig, use_container_width=True)

    st.subheader("Histórico simulado")
    st.dataframe(trades.tail(100), use_container_width=True)
    if open_pos:
        st.info(f"Existe uma posição simulada ainda aberta. Resultado não realizado aproximado: {open_pos['resultado_nao_realizado']:.5f} USDT.")
    if len(trades) == 0:
        st.info("Nenhuma operação foi gerada nesse recorte. Isso é normal: o ORION deve ficar sem operar quando não encontra sinal.")
    st.caption("Importante: taxas e slippage são estimativas configuráveis. Resultados passados não garantem resultados futuros. Este protótipo ainda não contém IA treinada.")
except requests.RequestException as e:
    st.error(f"Não foi possível consultar a Binance agora: {e}")
    st.info("Tente novamente mais tarde. Nenhuma ordem foi enviada.")
except Exception as e:
    st.error(f"Falha ao processar os dados: {e}")
    st.info("Nenhuma ordem foi enviada.")

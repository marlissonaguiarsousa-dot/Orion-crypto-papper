"""
ORION v2 paper engine.
Public market data only. No credentials, no private endpoints, no real orders.
"""
import sqlite3
import time
from datetime import datetime, timezone
import requests
import pandas as pd

DB = "orion_paper.db"
ENDPOINTS = [
    "https://data-api.binance.vision/api/v3/klines",
    "https://api1.binance.com/api/v3/klines",
    "https://api2.binance.com/api/v3/klines",
    "https://api3.binance.com/api/v3/klines",
]
SYMBOL = "BTCUSDT"
INTERVAL = "5m"
START_BALANCE = 100.0
RISK = 0.005
DAILY_LOSS = 0.02
FEE = 0.001
SLIPPAGE = 0.0005
RR = 1.8
MAX_TRADES_DAY = 4

def connect():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS state (
        id INTEGER PRIMARY KEY CHECK(id=1), cash REAL NOT NULL,
        day TEXT, day_start REAL, day_trades INTEGER DEFAULT 0,
        day_locked INTEGER DEFAULT 0, last_candle INTEGER DEFAULT 0,
        status TEXT, updated TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, entry_time TEXT, exit_time TEXT,
        symbol TEXT, side TEXT, entry REAL, exit REAL, qty REAL,
        reason TEXT, pnl REAL, balance REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS position (
        id INTEGER PRIMARY KEY CHECK(id=1), entry_time TEXT, entry REAL,
        qty REAL, notional REAL, entry_fee REAL, stop REAL, target REAL)""")
    c.execute("""INSERT OR IGNORE INTO state
        (id,cash,day,day_start,day_trades,day_locked,last_candle,status,updated)
        VALUES (1,?,?,?,0,0,0,'Iniciando',?)""",
        (START_BALANCE, datetime.now(timezone.utc).date().isoformat(),
         START_BALANCE, datetime.now(timezone.utc).isoformat()))
    # Upgrade the untouched paper account from the previous 4.50 USDT test balance.
    # Never reset an account that already has trades or an open simulated position.
    trade_count = c.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    open_position = c.execute("SELECT 1 FROM position WHERE id=1").fetchone()
    current = c.execute("SELECT cash FROM state WHERE id=1").fetchone()
    if trade_count == 0 and open_position is None and current and abs(float(current["cash"]) - 4.5) < 1e-9:
        c.execute("UPDATE state SET cash=?, day_start=? WHERE id=1",
                  (START_BALANCE, START_BALANCE))
    c.commit()
    return c

def candles():
    params = {"symbol": SYMBOL, "interval": INTERVAL, "limit": 300}
    errors = []
    for url in ENDPOINTS:
        try:
            r = requests.get(url, params=params, timeout=12)
            r.raise_for_status()
            raw = r.json()
            if isinstance(raw, list) and len(raw) > 60:
                names = ["open_time","open","high","low","close","volume","close_time",
                         "qv","trades","tb","tq","ignore"]
                d = pd.DataFrame(raw, columns=names)
                for col in ["open","high","low","close","volume"]:
                    d[col] = pd.to_numeric(d[col], errors="coerce")
                now = int(time.time() * 1000)
                d = d[d.close_time < now].copy()
                d["time"] = pd.to_datetime(d.open_time, unit="ms", utc=True)
                d = d.set_index("time").sort_index()
                return d[["open","high","low","close","volume"]].dropna(), url
        except Exception as e:
            errors.append(f"{url}: {e}")
    raise RuntimeError("Falha nos endpoints públicos: " + " | ".join(errors))

def signal_frame(d):
    x = d.copy()
    x["ema20"] = x.close.ewm(span=20, adjust=False).mean()
    x["ema50"] = x.close.ewm(span=50, adjust=False).mean()
    delta = x.close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    x["rsi"] = 100 - 100 / (1 + rs)
    x["volma"] = x.volume.rolling(20).mean()
    x["atr"] = pd.concat([
        x.high-x.low, (x.high-x.close.shift()).abs(),
        (x.low-x.close.shift()).abs()], axis=1).max(axis=1).ewm(alpha=1/14, adjust=False).mean()
    x["signal"] = ((x.ema20 > x.ema50) &
                   (x.close.shift(1) < x.ema20.shift(1)) &
                   (x.close > x.ema20) &
                   x.rsi.between(48,66) &
                   (x.volume > x.volma))
    return x.dropna()

def process(c, x):
    st = c.execute("SELECT * FROM state WHERE id=1").fetchone()
    candle_time = x.index[-1]
    candle_ms = int(candle_time.timestamp() * 1000)
    if candle_ms <= st["last_candle"]:
        return
    row = x.iloc[-1]
    day = candle_time.date().isoformat()
    cash = float(st["cash"])
    day_start = float(st["day_start"] if st["day"] == day else cash)
    day_trades = int(st["day_trades"] if st["day"] == day else 0)
    locked = bool(st["day_locked"] if st["day"] == day else False)
    pos = c.execute("SELECT * FROM position WHERE id=1").fetchone()

    if pos:
        exit_px = None
        reason = None
        if row.low <= pos["stop"]:
            exit_px, reason = pos["stop"], "STOP"
        elif row.high >= pos["target"]:
            exit_px, reason = pos["target"], "ALVO"
        if exit_px is not None:
            exit_px *= (1-SLIPPAGE)
            gross = (exit_px-pos["entry"])*pos["qty"]
            exit_fee = exit_px*pos["qty"]*FEE
            pnl = gross-exit_fee-pos["entry_fee"]
            cash += pos["notional"] + gross - exit_fee
            c.execute("""INSERT INTO trades
                (entry_time,exit_time,symbol,side,entry,exit,qty,reason,pnl,balance)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (pos["entry_time"], candle_time.isoformat(), SYMBOL, "COMPRA",
                 pos["entry"], exit_px, pos["qty"], reason, pnl, cash))
            c.execute("DELETE FROM position WHERE id=1")
            pos = None

    equity = cash
    if pos:
        mark = float(row.close)
        equity += pos["notional"] + (mark-pos["entry"])*pos["qty"] - mark*pos["qty"]*FEE
    if equity <= day_start*(1-DAILY_LOSS):
        locked = True

    if pos is None and not locked and day_trades < MAX_TRADES_DAY and len(x) >= 2:
        prev = x.iloc[-2]
        if bool(prev.signal) and row.open > 0 and prev.atr > 0:
            # The signal is confirmed only after this candle closes. Enter at its close\n            # to avoid pretending we could fill at an already-passed candle open.\n            entry = float(row.close)*(1+SLIPPAGE)
            stop_dist = max(float(prev.atr)*1.5, entry*0.001)
            qty = min(cash*RISK/stop_dist, cash/(entry*(1+FEE)))
            notional = qty*entry
            if qty > 0 and notional >= 1.0:
                fee = notional*FEE
                cash -= notional+fee
                c.execute("""INSERT OR REPLACE INTO position
                    (id,entry_time,entry,qty,notional,entry_fee,stop,target)
                    VALUES (1,?,?,?,?,?,?,?)""",
                    (candle_time.isoformat(),entry,qty,notional,fee,
                     entry-stop_dist,entry+stop_dist*RR))
                day_trades += 1

    c.execute("""UPDATE state SET cash=?,day=?,day_start=?,day_trades=?,
        day_locked=?,last_candle=?,status=?,updated=? WHERE id=1""",
        (cash, day, day_start, day_trades, int(locked), candle_ms,
         "Monitorando mercado (simulação)", datetime.now(timezone.utc).isoformat()))
    c.commit()

def main():
    c = connect()
    while True:
        try:
            d, endpoint = candles()
            x = signal_frame(d)
            if len(x) >= 2:
                process(c, x)
            c.execute("UPDATE state SET status=?,updated=? WHERE id=1",
                      ("Monitorando mercado (simulação) — " + endpoint.split("/")[2],
                       datetime.now(timezone.utc).isoformat()))
            c.commit()
        except Exception as e:
            c.execute("UPDATE state SET status=?,updated=? WHERE id=1",
                      ("Aguardando dados: " + str(e)[:350],
                       datetime.now(timezone.utc).isoformat()))
            c.commit()
        time.sleep(30)

if __name__ == "__main__":
    main()

"""Ege Swing Desk - engine. Long-only, daily bars. Used by run.py (GitHub Actions) and size.py (Claude)."""
import json, math, os
from io import StringIO
import numpy as np, pandas as pd

ETFS = {"SPY", "QQQ", "IWM", "DIA", "SMH", "XLE", "XLV", "XLF", "XLI", "XLK", "XLY", "XLP", "XLU", "XLB", "GLD", "SLV", "GDX", "TLT", "IBIT"}
GOLD = {"GC=F", "SI=F", "GLD", "SLV", "GDX"}
BENCH = {"BIST": "XU100.IS", "crypto": "BTC-USD", "gold": "GC=F"}
NOT_TRADABLE = {"XU100.IS", "XU030.IS", "USDTRY=X", "^VIX", "GC=F", "SI=F"}
REG_TXT = {2: "🟢 Uygun", 1: "🟡 Dikkatli", 0: "🔴 Zayıf"}
SETUP_TXT = {"BREAKOUT": "Zirve kırılımı", "PULLBACK": "Trend içi geri çekilme", "BOUNCE": "Sert düşüş tepkisi", "DIP": "Trend içi kısa düşüş",
             "S_BREAKDOWN": "Dip kırılımı (short)", "S_RALLY": "Düşüş trendinde tepki satışı (short)", "S_POP": "Düşüş trendinde aşırı alım (short)"}
SHORTS = {"S_BREAKDOWN", "S_RALLY", "S_POP"}

def group(s):
    if s.endswith(".IS"): return "BIST"
    if s.endswith("-USD"): return "crypto"
    if s in GOLD: return "gold"
    if s in ETFS: return "ETF"
    return "stock"

def market(s):
    g = group(s)
    return {"BIST": "BIST", "crypto": "KRIPTO", "gold": "ALTIN"}.get(g, "ABD")

def bench(s): return BENCH.get(group(s), "SPY")

def load(p):
    raw = open(p, encoding="utf-8").read()
    if raw.lstrip().startswith("["): raw = json.loads(raw)[0]["text"]
    sep = ";" if raw.split("\n", 1)[0].count(";") else ","
    df = pd.read_csv(StringIO(raw), sep=sep)
    df.columns = [c.lower() for c in df.columns]
    dcol = "datetime" if "datetime" in df else "date"
    df[dcol] = pd.to_datetime(df[dcol], utc=False).dt.tz_localize(None) if hasattr(df[dcol], "dt") else pd.to_datetime(df[dcol])
    if "volume" not in df: df["volume"] = np.nan
    df = df.rename(columns={dcol: "date"}).dropna(subset=["close"]).sort_values("date").drop_duplicates("date").set_index("date")
    return df[["open", "high", "low", "close", "volume"]].astype(float)

def W(s, n): return s.ewm(alpha=1 / n, adjust=False).mean()
def rsi(c, n):
    d = c.diff(); return 100 - 100 / (1 + W(d.clip(lower=0), n) / W(-d.clip(upper=0), n).replace(0, np.nan))

def feats(df):
    f = df.copy(); c = f.close; pc = c.shift(1)
    tr = pd.concat([f.high - f.low, (f.high - pc).abs(), (f.low - pc).abs()], axis=1).max(axis=1)
    f["atr"] = W(tr, 14)
    for n in (5, 20, 50, 200): f[f"sma{n}"] = c.rolling(n).mean()
    f["rsi14"] = rsi(c, 14); f["rsi2"] = rsi(c, 2)
    f["hi55"] = f.high.rolling(55).max().shift(1)
    f["volr"] = f.volume / f.volume.rolling(20).mean()
    f["dvol"] = (f.close * f.volume).rolling(20).mean()
    f["up50"] = f.sma50 > f.sma50.shift(10)
    f["rng"] = (c - f.low) / (f.high - f.low).replace(0, np.nan)
    f["down3"] = (c < pc) & (pc < c.shift(2)) & (c.shift(2) < c.shift(3))
    return f

def setups(f):
    c = f.close; up = (c > f.sma200) & (f.sma50 > f.sma200)
    return {"BREAKOUT": up & (c > f.hi55) & (f.volr.fillna(1.5) > 1.3) & (f.rng > 0.6),
            "PULLBACK": up & f.up50 & f.rsi14.between(35, 50) & (c > f.sma50 - 0.5 * f.atr),
            "BOUNCE": (c < f.sma200) & (f.rsi2 < 5) & f.down3 & (c < f.sma20 - 2 * f.atr),
            "DIP": (c > f.sma200) & (f.rsi2 < 10)}

def short_setups(f):
    c = f.close; dn = (c < f.sma200) & (f.sma50 < f.sma200); lo55 = f.low.rolling(55).min().shift(1)
    return {"S_BREAKDOWN": dn & (c < lo55) & (f.volr.fillna(1.5) > 1.3) & (f.rng < 0.4),
            "S_RALLY": dn & (f.sma50 < f.sma50.shift(10)) & f.rsi14.between(50, 65) & (c < f.sma50 + 0.5 * f.atr),
            "S_POP": (c < f.sma200) & (f.rsi2 > 90)}

def neg(f):
    """Mirror prices so a long simulation on the result equals a short on f."""
    g = f.copy()
    g["open"], g["high"], g["low"], g["close"], g["sma5"] = -f.open, -f.low, -f.high, -f.close, -f.sma5
    return g

def all_setups(f):
    s = setups(f); s.update(short_setups(f)); return s

def regime(f):
    c = f.close
    return pd.Series(np.where((c > f.sma200) & (f.sma50 > f.sma200) & (c > f.sma50), 2,
                     np.where((c > f.sma200) | (c > f.sma50), 1, 0)), index=f.index)

# entry: "stop" = buy-stop at signal high + 0.1 ATR (next session only); "limit" = limit buy at close + 0.5 ATR before next open
EXIT = {"BREAKOUT": dict(e="stop", sa=2.0, t1=2.0, t2=4.0, days=20),
        "PULLBACK": dict(e="stop", sa=2.0, t1=1.5, t2=3.0, days=15),
        "BOUNCE":   dict(e="limit", sa=2.0, days=5, rule=True),
        "DIP":      dict(e="limit", sa=2.5, days=7, rule=True),
        "S_BREAKDOWN": dict(e="stop", sa=2.0, t1=2.0, t2=4.0, days=20),
        "S_RALLY":  dict(e="stop", sa=2.0, t1=1.5, t2=3.0, days=15),
        "S_POP":    dict(e="limit", sa=2.5, days=7, rule=True)}

def order_levels(setup, L, X=None):
    """Returns real-price (entry, stop, t1, t2). For shorts: entry below, stop above, targets below."""
    X = X or EXIT[setup]
    if setup in SHORTS:
        if X["e"] == "stop": entry = L.low - 0.1 * L.atr; stop = entry + X["sa"] * L.atr
        else: entry = L.close - 0.5 * L.atr; stop = L.close + X["sa"] * L.atr
        risk = stop - entry
        return entry, stop, (entry - X["t1"] * risk if X.get("t1") else None), (entry - X["t2"] * risk if X.get("t2") else None)
    if X["e"] == "stop": entry = L.high + 0.1 * L.atr; stop = entry - X["sa"] * L.atr
    else: entry = L.close + 0.5 * L.atr; stop = L.close - X["sa"] * L.atr
    risk = entry - stop
    t1 = entry + X["t1"] * risk if X.get("t1") else None
    t2 = entry + X["t2"] * risk if X.get("t2") else None
    return entry, stop, t1, t2

def simulate(f, i, setup, cost=0.001):
    """Trade from signal bar i (int position). Shorts are simulated as longs on mirrored prices."""
    if setup in SHORTS and not f.attrs.get("neg"): f = neg(f); f.attrs["neg"] = True
    X = EXIT[setup]; n = len(f)
    if i + 1 >= n: return dict(status="bekliyor")
    L = f.iloc[i]; entry, stop, t1, t2 = order_levels(setup if setup not in SHORTS else "_mirror_" + EXIT[setup]["e"], L, X); j = i + 1; J = f.iloc[j]
    if X["e"] == "stop":
        if J.high < entry: return dict(status="iptal", why="tetiklenmedi", R=0.0)
        entry = max(entry, J.open)
    else:
        if J.open > entry: return dict(status="iptal", why="açılış limitin üstünde", R=0.0)
        entry = min(J.open, entry)
    risk = entry - stop
    if risk <= 0: return dict(status="iptal", why="açılış stopun altında", R=0.0)
    half, pnl = False, 0.0
    for k in range(j, n):
        r = f.iloc[k]; w = 0.5 if half else 1.0
        if r.low <= stop:
            px = stop if k == j else min(stop, r.open); pnl += w * (px - entry); why = "stop"; break
        if t1 is not None and not half and r.high >= t1: pnl += 0.5 * (t1 - entry); half = True; stop = max(stop, entry); w = 0.5
        if t2 is not None and r.high >= t2: pnl += w * (t2 - entry); why = "hedef2"; break
        if X.get("rule") and k > j and r.close > r.sma5: pnl += w * (r.close - entry); why = "kural çıkışı"; break
        if k - j + 1 >= X["days"]: pnl += w * (r.close - entry); why = "süre doldu"; break
    else:
        last = f.iloc[-1]; w = 0.5 if half else 1.0
        open_r = ((0.5 * (t1 - entry) if half else 0) + w * (last.close - entry)) / risk
        return dict(status="açık", entry=abs(entry), stop=abs(stop), R=round(open_r, 2), days=n - j, half=half)
    ae = abs(entry); R = (pnl - 2 * cost * ae) / risk
    return dict(status="kapandı", why=why, entry=abs(entry), R=round(R, 3), ret=(pnl - 2 * cost * ae) / ae, costR=2 * cost * ae / risk, days=k - j + 1,
                exit_date=str(f.index[k].date()))

def stats(rs):
    r = pd.Series(rs, dtype=float)
    if len(r) == 0: return dict(n=0)
    pf = r[r > 0].sum() / max(1e-9, -r[r < 0].sum())
    return dict(n=int(len(r)), win=round(float((r > 0).mean() * 100), 1), avgR=round(float(r.mean()), 3), pf=round(float(min(pf, 99)), 2))

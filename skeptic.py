"""Skeptic: backtest sonucunu çürütmeye çalışır. Eşikler sonuç görülmeden sabitlendi (2026-12-27); sonuca bakıp gevşetme.
Kademe: KANITLI (tam risk) · DENEME (risk tavanı %1) · RED (kart yok)."""
import csv, hashlib, inspect, math, os
from statistics import NormalDist
import numpy as np, pandas as pd
import desk as D

T_PROVEN, T_TRIAL, TRIAL_RISK = 3.0, 1.65, 1.0
COST_STRESS = 3            # maliyet 3 katına çıkarsa hâlâ kârda mı
MIN_MONTHS = 12            # KANITLI için en az bu kadar farklı ay
BIST_JUMP = 0.21           # BIST günlük limitinin üstünde hareket = düzeltilmemiş bedelsiz/hatalı veri
BIST_LOCK = 1.095          # gün boyu tavanda kilitli = alış gerçekte dolmaz

def luck_bar(n):
    """n değersiz fikrin en şanslısından beklenen t değeri (Bailey & Lopez de Prado)."""
    if n < 2: return 0.0
    q, g = NormalDist().inv_cdf, 0.5772156649
    return (1 - g) * q(1 - 1 / n) + g * q(1 - 1 / (n * math.e))

def cluster_t(R, dates):
    """Aynı ayda açılan işlemler birbirine benzer; ay bazında kümelenmiş t."""
    r = pd.Series(np.asarray(R, float)); m = pd.Series(pd.to_datetime(np.asarray(dates))).dt.to_period("M")
    if len(r) < 2: return 0.0, int(m.nunique())
    s = (r - r.mean()).groupby(m).sum(); G = len(s)
    if G < 2: return 0.0, G
    se = math.sqrt((s ** 2).sum() * G / (G - 1)) / len(r)
    return (float(r.mean() / se) if se > 0 else 0.0), G

def bad_trade(f, i, exit_date, g):
    """BIST işlemi gerçekte yapılamaz ya da verisi bozuk mu? None / 'veri' / 'tavan'."""
    if g != "BIST": return None
    c = f.close; k = f.index.searchsorted(pd.Timestamp(exit_date))
    if f.low.iloc[i + 1] >= c.iloc[i] * BIST_LOCK: return "tavan"
    ch = c.iloc[max(0, i - 55):k + 1].pct_change().abs()
    return "veri" if (ch > BIST_JUMP).any() else None

def lookahead(fx, n_sym=40, n_date=4, seed=7):
    """Seri t gününde kesilince t günündeki sinyal değişiyorsa kural geleceği görüyordur. Sapan sinyal sayısı."""
    rng = np.random.default_rng(seed); syms = sorted(fx); bad = tot = 0
    for s in rng.choice(syms, min(n_sym, len(syms)), replace=False):
        f = fx[s]; full = D.all_setups(f); reg = D.regime(f)
        for i in rng.integers(210, len(f), n_date):
            cut = D.feats(f[["open", "high", "low", "close", "volume"]].iloc[:i + 1])
            pairs = [(bool(v.iloc[-1]), bool(full[k].iloc[i])) for k, v in D.all_setups(cut).items()]
            pairs.append((int(D.regime(cut).iloc[-1]), int(reg.iloc[i])))
            tot += len(pairs); bad += sum(a != b for a, b in pairs)
    return bad, tot

def config_id():
    src = "".join(inspect.getsource(x) for x in (D.feats, D.setups, D.short_setups, D.regime, D.order_levels, D.simulate)) + repr(D.EXIT)
    return hashlib.sha256(src.encode()).hexdigest()[:10]

def count_trials(path, cells, today):
    """Kural kodu her değiştiğinde denenen hücreler deftere eklenir. Satır silinmez. Toplam deneme sayısını döndürür."""
    rows = list(csv.DictReader(open(path, encoding="utf-8"))) if os.path.exists(path) else []
    cid = config_id()
    if cid not in {r["surum"] for r in rows}:
        rows.append(dict(tarih=today, surum=cid, deneme=cells, aciklama="kural kodu değişti"))
        with open(path, "w", newline="", encoding="utf-8") as h:
            w = csv.DictWriter(h, ["tarih", "surum", "deneme", "aciklama"]); w.writeheader(); w.writerows(rows)
    return sum(int(r["deneme"]) for r in rows)

def judge(d, trials, leak=0):
    """d: hücrenin 2020 sonrası temiz işlemleri (R, costR, date, sym)."""
    t, months = cluster_t(d.R, d.date); bar = max(T_PROVEN, luck_bar(trials)); avg = d.R.mean()
    stress = (d.R - (COST_STRESS - 1) * d.costR).mean()
    top = d.groupby("sym").R.sum().idxmax(); rest = d[d.sym != top].R.sort_values()
    rest = rest.iloc[:len(rest) - max(1, math.ceil(len(rest) * 0.01))]; robust = float(rest.mean()) if len(rest) else 0.0
    yr = d.groupby(pd.to_datetime(d.date).dt.year).R.mean(); good = float((yr > 0).mean())
    why = []
    if leak: why.append("geleceği görüyor")
    if stress <= 0: why.append("3x maliyette zarar")
    if robust <= 0: why.append("kâr birkaç işlemden geliyor")
    if t < T_TRIAL: why.append(f"t {t:.2f} < {T_TRIAL}")
    if why: tier = "RED"
    else:
        if t < bar: why.append(f"t {t:.2f} < {bar:.2f}")
        if months < MIN_MONTHS: why.append(f"yalnızca {months} ay")
        if good < 0.5: why.append("yılların yarısından azı kârlı")
        tier = "DENEME" if why else "KANITLI"
    return dict(tier=tier, t=round(t, 2), bar=round(bar, 2), n=len(d), avgR=round(float(avg), 3), stres=round(float(stress), 3),
                saglam=round(robust, 3), ay=months, iyi_yil=round(good * 100), neden=", ".join(why))

def drift(rows, allow):
    """Canlı karne backtestin belirgin altındaysa setup|grup askıya alınır (en az 8 kapanan işlem)."""
    out = {}; by = {}
    for r in rows:
        if r.get("status") == "kapandı": by.setdefault(f"{r['setup']}|{D.group(r['sym'])}", []).append(r["R"])
    for k, rs in by.items():
        exp = [v["avgR"] for a, v in allow.items() if a.startswith(k + "|")]
        if len(rs) < 8 or not exp: continue
        sd = max(1.0, float(np.std(rs, ddof=1))); t = (np.mean(rs) - min(exp)) / (sd / math.sqrt(len(rs)))
        if t < -2: out[k] = f"canlı {len(rs)} işlem ort. {np.mean(rs):+.2f}R, beklenen {min(exp):+.2f}R"
    return out

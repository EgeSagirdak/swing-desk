"""python run.py fetch [--period 2y] [--dir data] | scan | backtest
Outputs: out/signals.json (latest), out/history/<date>.json, out/scoreboard.{json,md}, out/backtest.md, rules.json"""
import sys, os, glob, json, datetime as dt
import numpy as np, pandas as pd
import desk as D
import skeptic as K

ROOT = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(ROOT, "out")
CLOSE_UTC = {"BIST": (15, 15), "ABD": (21, 10)}          # daily bar complete after this UTC time

def fname(s): return s.replace("=", "_").replace("^", "_")

def fetch(period="2y", d="data"):
    import yfinance as yf
    from universe import all_symbols
    os.makedirs(os.path.join(ROOT, d), exist_ok=True); syms = all_symbols(); ok = 0
    for i in range(0, len(syms), 100):
        chunk = syms[i:i + 100]
        df = yf.download(chunk, period=period, interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
        for s in chunk:
            try:
                x = df[s].dropna(subset=["Close"]) if isinstance(df.columns, pd.MultiIndex) else df.dropna(subset=["Close"])
                if len(x) < 30: continue
                x = x.reset_index().rename(columns=str.lower)[["date", "open", "high", "low", "close", "volume"]]
                x.to_csv(os.path.join(ROOT, d, fname(s) + ".csv"), index=False); ok += 1
            except Exception: pass
    miss = [s for s in syms if not os.path.exists(os.path.join(ROOT, d, fname(s) + ".csv"))]
    if miss:
        import time; time.sleep(20)
        for s in miss:
            try:
                x = yf.download(s, period=period, interval="1d", auto_adjust=True, progress=False, multi_level_index=False).dropna(subset=["Close"])
                if len(x) >= 30:
                    x.reset_index().rename(columns=str.lower)[["date", "open", "high", "low", "close", "volume"]].to_csv(os.path.join(ROOT, d, fname(s) + ".csv"), index=False); ok += 1
            except Exception: pass
    print(f"fetch: {ok}/{len(syms)} sembol")
    if ok < 100: sys.exit("fetch: veri alınamadı (Yahoo sınırı?)")

def load_all(d="data"):
    from universe import all_symbols
    now = dt.datetime.utcnow(); today = pd.Timestamp(now.date()); fx = {}
    for s in all_symbols():
        p = os.path.join(ROOT, d, fname(s) + ".csv")
        if not os.path.exists(p): continue
        try: df = D.load(p)
        except Exception: continue
        m = D.market(s)
        if len(df) and df.index[-1] >= today:                   # drop incomplete bar of today
            h = CLOSE_UTC.get(m)
            if h is None or (now.hour, now.minute) < h: df = df[df.index < today]
        if len(df) >= 220: fx[s] = D.feats(df)
    return fx

def liquid(s, L, usdtry=None):
    g = D.group(s)
    if g in ("crypto", "gold"): return True
    if g == "BIST": return usdtry is not None and L.dvol / usdtry >= 1.5e6      # USD bazlı (TL enflasyon yanlılığı yok)
    return L.close >= 5 and L.dvol >= 20e6

def rules():
    return json.load(open(os.path.join(ROOT, "rules.json")))

def scan():
    fx = load_all(); R = rules(); regs, flips = {}, {}
    for b in ("XU100.IS", "SPY", "BTC-USD", "GC=F"):
        if b not in fx: continue
        f = fx[b]; L = f.iloc[-1]; v = int(D.regime(f).iloc[-1]); regs[b] = v; need = max(L.sma50, L.sma200)
        flips[D.market(b) if b != "XU100.IS" else "BIST"] = dict(sembol=b, hava=D.REG_TXT[v], tarih=str(f.index[-1].date()), kapanis=round(L.close, 2),
            sma50=round(L.sma50, 2), sma200=round(L.sma200, 2),
            uygun_icin=(f"kapanış > {need:.2f}" if L.sma50 > L.sma200 else f"50g ort. 200g ort.u yukarı kesmeli ({L.sma50:.2f} → {L.sma200:.2f}) ve kapanış > {need:.2f}"),
            dikkatli_icin=f"kapanış > {min(L.sma50, L.sma200):.2f}", dikkatli_seviye=round(min(L.sma50, L.sma200), 2), uygun_seviye=round(need, 2))
    MG = {"ABD": {"stock", "ETF"}, "BIST": {"BIST"}, "KRIPTO": {"crypto"}, "ALTIN": {"gold"}}
    for m, v in flips.items():
        ac = {}
        for k, rule in R["allow"].items():
            st, g, rg = k.split("|")
            if g in MG.get(m, set()): ac.setdefault(rg, []).append(f"{D.SETUP_TXT[st]} ({'ETF' if g == 'ETF' else 'hisse' if g in ('stock', 'BIST') else g}, ort. {rule['avgR']:+.2f}R)")
        v["acilan"] = ac
    sigs, watch, radar = [], [], []
    sp = os.path.join(OUT, "scoreboard.json"); aski = K.drift(json.load(open(sp)) if os.path.exists(sp) else [], R["allow"])
    R["allow"] = {k: v for k, v in R["allow"].items() if k.rsplit("|", 1)[0] not in aski}
    ut = float(fx["USDTRY=X"].close.iloc[-1]) if "USDTRY=X" in fx else None
    for s, f in fx.items():
        if s in D.NOT_TRADABLE: continue
        L = f.iloc[-1]
        if not liquid(s, L, ut): continue
        g = D.group(s); mr = regs.get(D.bench(s), 1); last = {k: bool(v.iloc[-1]) for k, v in D.all_setups(f).items()}
        for st, ok in last.items():
            key = f"{st}|{g}|{mr}"
            if not ok or key not in R["allow"]: continue
            rule = R["allow"][key]; entry, stop, t1, t2 = D.order_levels(st, L)
            if abs(entry - stop) <= 0: continue
            sigs.append(dict(sym=s, piyasa=D.market(s), grp=g, setup=st, yon="SHORT" if st in D.SHORTS else "LONG", ad=D.SETUP_TXT[st], emir_tipi=D.EXIT[st]["e"], giris=round(entry, 4),
                             stop=round(stop, 4), t1=None if t1 is None else round(t1, 4), t2=None if t2 is None else round(t2, 4),
                             sma5=round(L.sma5, 4), sure_gun=D.EXIT[st]["days"], kapanis=round(L.close, 4), atr=round(L.atr, 4), tarih=str(f.index[-1].date()),
                             hava=D.REG_TXT[mr], risk_pct=rule["risk"] if mr == 2 else min(rule["risk"], 2.0), kanit=rule["txt"], score=round(rule["avgR"] + (0.05 if mr == 2 else 0), 3)))
        okr = {int(k.split("|")[2]) for k in R["allow"] if k.startswith(f"BREAKOUT|{g}|")}
        if okr and not last["BREAKOUT"] and L.close > L.sma200 and L.sma50 > L.sma200 and L.atr > 0:
            gap = (L.hi55 - L.close) / L.atr
            if 0 < gap <= 1.5:
                t = max(L.hi55, L.high) + 0.1 * L.atr
                watch.append(dict(sym=s, piyasa=D.market(s), tetik=round(t, 4), stop=round(t - 2 * L.atr, 4), hedef1=round(t + 4 * L.atr, 4),
                                  mesafe_atr=round(gap, 2), aktif=mr in okr, gerekli_hava=min(okr)))
        if g in ("stock", "BIST") and L.close < L.sma200 and L.rsi2 < 30 and not last["BOUNCE"] and any(k.startswith(f"BOUNCE|{g}|") for k in R["allow"]):
            z = L.sma20 - 2 * L.atr
            if L.close > z: radar.append(dict(sym=s, piyasa=D.market(s), kapanis=round(L.close, 4), rsi2=round(L.rsi2, 1), bolge=round(z, 4), uzaklik_pct=round((L.close / z - 1) * 100, 1)))
    sigs.sort(key=lambda x: -x["score"]); watch.sort(key=lambda x: x["mesafe_atr"]); radar.sort(key=lambda x: x["uzaklik_pct"])
    now = dt.datetime.utcnow()
    usdtry = round(float(fx["USDTRY=X"].close.iloc[-1]), 4) if "USDTRY=X" in fx else None
    snap = {s: dict(d=str(f.index[-1].date()), c=round(f.close.iloc[-1], 4), sma5=round(f.sma5.iloc[-1], 4), sma20=round(f.sma20.iloc[-1], 4),
                    sma50=round(f.sma50.iloc[-1], 4), sma200=round(f.sma200.iloc[-1], 4), atr=round(f.atr.iloc[-1], 4), rsi2=round(f.rsi2.iloc[-1], 1),
                    rsi14=round(f.rsi14.iloc[-1], 1), hi55=round(f.hi55.iloc[-1], 4), ret5=round((f.close.iloc[-1] / f.close.iloc[-6] - 1) * 100, 2),
                    son4=[round(x, 4) for x in f.close.iloc[-4:].tolist()]) for s, f in fx.items()}
    os.makedirs(OUT, exist_ok=True)
    json.dump(dict(uretim_utc=now.strftime("%Y-%m-%d %H:%M"), semboller=snap), open(os.path.join(OUT, "snapshot.json"), "w"), ensure_ascii=False, default=float)
    out = dict(uretim_utc=now.strftime("%Y-%m-%d %H:%M"), sembol_sayisi=len(fx), usdtry=usdtry, askida=aski, hava=flips, sinyaller=sigs,
               tetik_listesi=watch[:12], tepki_radari=radar[:8])
    os.makedirs(os.path.join(OUT, "history"), exist_ok=True)
    json.dump(out, open(os.path.join(OUT, "signals.json"), "w"), ensure_ascii=False, indent=1, default=float)
    hp = os.path.join(OUT, "history", now.strftime("%Y-%m-%d") + ".json")
    old = json.load(open(hp)) if os.path.exists(hp) else []
    seen = {(x["sym"], x["setup"], x["tarih"]) for x in old}
    old += [x for x in sigs if (x["sym"], x["setup"], x["tarih"]) not in seen]
    json.dump(old, open(hp, "w"), ensure_ascii=False, indent=1, default=float)
    scoreboard(fx)
    print(f"scan: {len(fx)} sembol, {len(sigs)} sinyal, hava={ {k: v['hava'] for k, v in flips.items()} }")

def scoreboard(fx):
    """Forward test: every past signal (top 2 per market per signal date = 'kart') is simulated on data after it."""
    rows, seen = [], set()
    for p in sorted(glob.glob(os.path.join(OUT, "history", "*.json"))):
        day = json.load(open(p)); by = {}
        for x in sorted(day, key=lambda x: -x["score"]):
            k = (x["sym"], x["setup"], x["tarih"])
            if k in seen: continue
            seen.add(k); by.setdefault((x["piyasa"], x["tarih"]), []).append(x)
        for (m, t), xs in by.items():
            for rank, x in enumerate(xs):
                f = fx.get(x["sym"])
                if f is None: continue
                pos = f.index.searchsorted(pd.Timestamp(x["tarih"]))
                if pos >= len(f) or str(f.index[pos].date()) != x["tarih"]: continue
                r = D.simulate(f, pos, x["setup"])
                rows.append(dict(tarih=x["tarih"], sym=x["sym"], piyasa=m, setup=x["setup"], kart=rank < 2, **{k: v for k, v in r.items() if k != "half"}))
    df = pd.DataFrame(rows)
    for col in ("R", "why", "status", "kart"):
        if col not in df: df[col] = np.nan
    json.dump(rows, open(os.path.join(OUT, "scoreboard.json"), "w"), ensure_ascii=False, indent=1, default=float)
    lines = ["# İleriye dönük karne (otomatik)", "", f"Güncelleme: {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC. Kart = her piyasada günün ilk 2 sinyali.", ""]
    if len(df):
        cl = df[df.status == "kapandı"]
        for lab, sub in (("Kartlar", cl[cl.kart]), ("Tüm sinyaller", cl)):
            st = D.stats(sub.R.tolist()); lines.append(f"- **{lab}**: {st.get('n', 0)} kapanan işlem, kazanma %{st.get('win', '-')}, ort. {st.get('avgR', '-')}R, kâr faktörü {st.get('pf', '-')}")
        lines += ["", "| Tarih | Sembol | Setup | Durum | R |", "|---|---|---|---|---|"]
        for _, r in df[df.kart].sort_values("tarih", ascending=False).head(40).iterrows():
            lines.append(f"| {r.tarih} | {r.sym} | {r.setup} | {r.status}{(' (' + str(r.get('why')) + ')') if isinstance(r.get('why'), str) else ''} | {r.get('R', '')} |")
    open(os.path.join(OUT, "scoreboard.md"), "w").write("\n".join(lines) + "\n")

def backtest():
    """Evidence matrix: setup x group x regime. Allowed only if positive in-sample AND out-of-sample (2020+)."""
    fx = load_all("data_bt"); regs = {b: D.regime(fx[b]) for b in ("XU100.IS", "SPY", "BTC-USD", "GC=F") if b in fx}
    rows = []; drop = {}
    for s, f in fx.items():
        if s in D.NOT_TRADABLE or D.bench(s) not in regs: continue
        g = D.group(s); reg = regs[D.bench(s)].reindex(f.index).ffill().values
        if g in ("crypto", "gold"): liq = np.ones(len(f), bool)
        elif g == "BIST":
            u = fx["USDTRY=X"].close.reindex(f.index).ffill() if "USDTRY=X" in fx else None
            liq = ((f.dvol / u) >= 1.5e6).fillna(False).values if u is not None else np.ones(len(f), bool)
        else: liq = ((f.dvol >= 20e6) & (f.close >= 5)).values
        fn = D.neg(f); fn.attrs["neg"] = True
        for st, sig in D.all_setups(f).items():
            sv = sig.values; i = 210; ff = fn if st in D.SHORTS else f
            while i < len(f) - 2:
                if not sv[i] or not liq[i] or reg[i] != reg[i]: i += 1; continue
                r = D.simulate(ff, i, st)
                if r["status"] == "kapandı":
                    bad = K.bad_trade(f, i, r["exit_date"], g)
                    if bad: drop.setdefault((st, g), []).append((bad, r["R"]))
                    else: rows.append(dict(costR=r["costR"], sym=s, g=g, setup=st, reg=int(reg[i]), date=f.index[i], R=r["R"], ret=r["ret"], days=r["days"]))
                    i = f.index.searchsorted(pd.Timestamp(r["exit_date"])) + 1
                else: i += 1
    T = pd.DataFrame(rows); T["oos"] = T.date >= "2020-01-01"
    def ok(a, b, n):
        return a.get("n", 0) >= n and b.get("n", 0) >= n and a["avgR"] > 0.03 and b["avgR"] > 0.05 and b["pf"] > 1.2
    def rk(x): return 3.0 if x >= 0.3 else 2.0 if x >= 0.1 else 1.5
    leak, checked = K.lookahead(fx); os.makedirs(OUT, exist_ok=True)
    trials = K.count_trials(os.path.join(OUT, "trials.csv"), int(T.groupby(["setup", "g", "reg"]).ngroups), str(dt.date.today()))
    red, sk = {}, []
    allow, md = {}, ["# Backtest kanıt matrisi", "", f"{dt.datetime.utcnow():%Y-%m-%d}. {T.sym.nunique()} sembol, {len(T)} işlem. Komisyon+kayma %0,1/yön. "
                     "IS = 2020 öncesi, OOS = 2020-bugün (kuralların görmediği dönem). Bir hücre ancak iki dönemde de pozitifse izinli. "
                     "Hücre örneklemi küçükse, setup tüm havalarda birlikte iki dönemde de pozitif ve o havada negatif değilse düşük riskle izinli (✅*). "
                     "Not: bugünkü endeks üyeleriyle geriye test (hayatta kalan yanlılığı) sonuçları bir miktar şişirir.", "",
                     "| Setup | Grup | Hava | IS n | IS ortR | OOS n | OOS kazanç | OOS ortR | OOS PF | İzin |", "|---|---|---|---|---|---|---|---|---|---|"]
    for (st, g), dg in T.groupby(["setup", "g"]):
        pa, pb = D.stats(dg[~dg.oos].R), D.stats(dg[dg.oos].R); pooled = ok(pa, pb, 40)
        md.append(f"| {st} | {g} | Tüm havalar | {pa.get('n', 0)} | {pa.get('avgR', '-')} | {pb.get('n', 0)} | {pb.get('win', '-')} | {pb.get('avgR', '-')} | {pb.get('pf', '-')} | {'havuz ✅' if pooled else '—'} |")
        for rg, d in dg.groupby("reg"):
            a, b = D.stats(d[~d.oos].R), D.stats(d[d.oos].R)
            strict = ok(a, b, 25)
            soft = pooled and (b.get("n", 0) < 25 or b["avgR"] > 0) and (a.get("n", 0) < 25 or a["avgR"] > -0.05)
            mark = "✅" if strict else "✅*" if soft else "—"
            if strict or soft:
                src = d[d.oos] if b.get("n", 0) >= 25 else dg[dg.oos]; sb = b if b.get("n", 0) >= 25 else pb
                ret = src.ret.mean() * 100; days = src.days.mean()
                scope = f"{D.REG_TXT[int(rg)].split()[1]} havada" if b.get("n", 0) >= 25 else "tüm havalarda"
                key = f"{st}|{g}|{int(rg)}"; v = K.judge(src, trials, leak); sk.append((key, v))
                risk = rk(sb["avgR"]) if strict else min(2.0, rk(pb["avgR"]))
                if v["tier"] == "RED": red[key] = v["neden"]; mark = "❌ Skeptic"
                else:
                    if v["tier"] == "DENEME": risk = min(risk, K.TRIAL_RISK); mark = "🧪"
                    allow[key] = dict(risk=risk, avgR=sb["avgR"], kademe=v["tier"], t=v["t"],
                        txt=f"{v['tier']} (t={v['t']}) · 2020-26 {scope} {sb['n']} işlem: %{sb['win']:.0f} kazanç, ort. {sb['avgR']:+.2f}R ({ret:+.1f}%), ~{days:.0f} gün")
            md.append(f"| {st} | {g} | {D.REG_TXT[int(rg)]} | {a.get('n', 0)} | {a.get('avgR', '-')} | {b.get('n', 0)} | {b.get('win', '-')} | {b.get('avgR', '-')} | {b.get('pf', '-')} | {mark} |")
    json.dump(dict(uretim=str(dt.date.today()), allow=allow, red=red), open(os.path.join(ROOT, "rules.json"), "w"), ensure_ascii=False, indent=1)
    os.makedirs(OUT, exist_ok=True); open(os.path.join(OUT, "backtest.md"), "w").write("\n".join(md) + "\n")
    s2 = ["# Skeptic raporu", "", f"{dt.date.today()}. Şimdiye dek {trials} deneme sayıldı; şans eşiği {K.luck_bar(trials):.2f}, uygulanan eşik {max(K.T_PROVEN, K.luck_bar(trials)):.2f}. "
          f"Geleceği görme testi: {checked} kontrolde {leak} sapma.", "",
          "KANITLI = tam risk · DENEME = risk en fazla %1 · RED = kart verilmez. t, aynı ayda açılan işlemler tek küme sayılarak hesaplanır.", "",
          "| Hücre | Karar | n | ortR | t | 3x maliyet ortR | En iyi hisse ve en iyi %1 hariç | Ay | Kârlı yıl % | Neden |", "|---|---|---|---|---|---|---|---|---|---|"]
    s2 += [f"| {k.replace('|', ' / ')} | {v['tier']} | {v['n']} | {v['avgR']} | {v['t']} | {v['stres']} | {v['saglam']} | {v['ay']} | {v['iyi_yil']} | {v['neden']} |" for k, v in sk]
    s2 += ["", "## Elenen BIST işlemleri", "", "Tavan = gün boyu tavanda kilitli, alış dolmazdı. Veri = günlük limitin üstünde sıçrama (düzeltilmemiş bölünme/bedelsiz).", "",
           "| Setup | Tavan n | ortR | Veri n | ortR |", "|---|---|---|---|---|"]
    for (st, g), xs in sorted(drop.items()):
        a, b = [x[1] for x in xs if x[0] == "tavan"], [x[1] for x in xs if x[0] == "veri"]
        s2.append(f"| {st} | {len(a)} | {np.mean(a) if a else 0:.2f} | {len(b)} | {np.mean(b) if b else 0:.2f} |")
    open(os.path.join(OUT, "skeptic.md"), "w").write("\n".join(s2) + "\n")
    print(f"backtest: {len(T)} işlem, {len(allow)} izinli hücre")

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fetch":
        a = sys.argv[2:]; fetch(a[a.index("--period") + 1] if "--period" in a else "2y", a[a.index("--dir") + 1] if "--dir" in a else "data")
    elif cmd == "scan": scan()
    elif cmd == "backtest": backtest()

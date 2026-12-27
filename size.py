"""Claude tarafı: out/signals.json + Ege'nin nakdi -> Türkçe trade kartları.
python3 -I size.py out/signals.json --tl 44363 --usd 307 --usdtry 50.8 --piyasa ABD,KRIPTO,ALTIN [--open NVDA,THYAO.IS] [--max 3] [--json kartlar.json]"""
import sys, os, json, math, argparse

CLU = {"QQQ": "tech", "SMH": "tech", "NVDA": "tech", "AMD": "tech", "AVGO": "tech", "MU": "tech", "TSM": "tech", "SPY": "idx", "IWM": "idx", "DIA": "idx",
       "GLD": "gold", "GC=F": "gold", "SLV": "gold", "SI=F": "gold", "GDX": "gold", "BTC-USD": "crypto", "ETH-USD": "crypto", "SOL-USD": "crypto",
       "XRP-USD": "crypto", "IBIT": "crypto", "COIN": "crypto", "MSTR": "crypto", "GARAN.IS": "tr_bank", "AKBNK.IS": "tr_bank", "YKBNK.IS": "tr_bank",
       "ISCTR.IS": "tr_bank", "HALKB.IS": "tr_bank", "VAKBN.IS": "tr_bank", "TSKB.IS": "tr_bank", "SKBNK.IS": "tr_bank"}

def tr(x, d=2):
    s = f"{x:,.{d}f}"; return s.replace(",", "X").replace(".", ",").replace("X", ".")

ABD_KOM = 1.5          # Ege: ABD'de işlem başı 1,5 $ (alış + satış = 3 $); BIST komisyonsuz
MIN_NET_R = 0.10       # komisyon düşülünce beklenen kazanç en az bu kadar R olmalı

def brake(dd):
    """Düşüş freni: zirveden kayıp büyüdükçe boyut küçülür."""
    return 1.0 if dd < 0.05 else 0.5 if dd < 0.10 else 0.25 if dd < 0.15 else 0.0

def money(txt, usdtry):
    """'-18.08USD,1200TL' -> USD listesi. Nokta ondalıktır."""
    out = []
    for x in (y.strip().upper() for y in txt.split(",") if y.strip()):
        if x.endswith("USD"): out.append(float(x[:-3]))
        elif x.endswith("TL"): out.append(float(x[:-2]) / usdtry)
        else: raise SystemExit(f"--sonuc birimi yok: {x} (USD ya da TL yaz)")
    return out

def drawdown(eq_now, closed, open_pnl):
    """Sistem işlemlerinin sonuçlarından zirveye göre kayıp; para yatırma/çekme ve kur bunu bozmaz."""
    e = eq_now - open_pnl - sum(closed); peak = e
    for x in closed: e += x; peak = max(peak, e)
    return max(0.0, 1 - (e + open_pnl) / peak) if peak > 0 else 1.0

def main():
    a = argparse.ArgumentParser()
    a.add_argument("signals"); a.add_argument("--tl", type=float, required=True); a.add_argument("--usd", type=float, required=True)
    a.add_argument("--usdtry", type=float, required=True); a.add_argument("--piyasa", default="BIST,ABD,KRIPTO,ALTIN")
    a.add_argument("--open", default=""); a.add_argument("--max", type=int, default=3); a.add_argument("--json", default="")
    a.add_argument("--poz", default="", help="açık pozisyonlar SEMBOL:adet:giriş, virgülle; ondalık nokta")
    a.add_argument("--sonuc", default="", help="kapanan SİSTEM işlemlerinin net sonucu, eskiden yeniye. Eşittir ile yaz: --sonuc=-18.08USD,1200TL")
    o = a.parse_args(); S = json.load(open(o.signals))
    opened = [x for x in o.open.split(",") if x]; mk = o.piyasa.split(",")
    snap = {}
    if o.poz: snap = json.load(open(os.path.join(os.path.dirname(os.path.abspath(o.signals)), "snapshot.json")))["semboller"]
    pv = pp = 0.0; nodata = []
    for x in (y.strip() for y in o.poz.split(",") if y.strip()):
        sym, q, ent = x.rsplit(":", 2); q, ent = float(q), float(ent); fx = o.usdtry if sym.endswith(".IS") else 1.0
        if sym not in opened: opened.append(sym)
        if sym not in snap: nodata.append(sym)
        px = snap[sym]["c"] if sym in snap else ent
        pv += q * px / fx; pp += q * (px - ent) / fx
    eq_usd = o.tl / o.usdtry + o.usd + pv; dd = drawdown(eq_usd, money(o.sonuc, o.usdtry), pp); br = brake(dd); slots = max(0, min(o.max, 3 - len(opened)))
    used = {CLU.get(x, x) for x in opened}; per_m = {}; cards = []; pahali = []; left = {"TL": o.tl, "USD": o.usd}
    for s in S["sinyaller"]:
        if br == 0 or s["piyasa"] not in mk or s["sym"] in opened or len(cards) >= slots: continue
        k = CLU.get(s["sym"], s["sym"])
        if k in used or per_m.get(s["piyasa"], 0) >= 2: continue
        ccy = "TL" if s["piyasa"] == "BIST" else "USD"; eq = eq_usd * (o.usdtry if ccy == "TL" else 1)
        per = s["giris"] - s["stop"]
        if per <= 0: continue
        notional = min(max(eq * s["risk_pct"] / 100 / per * s["giris"], 0.15 * eq), 0.40 * eq) * br
        qty = notional / s["giris"]; qty = math.floor(qty) if ccy == "TL" else round(qty, 3)
        if qty <= 0 or qty * per / eq * 100 > 4.0: continue          # Ege kuralı: stop kaybı en fazla %4
        kom = 2 * ABD_KOM if s["piyasa"] in ("ABD", "ALTIN") else 0.0
        if kom and s.get("score", 0) - kom / (qty * per) < MIN_NET_R: pahali.append(s["sym"]); continue
        cash = left[ccy]; cost = qty * s["giris"]; left[ccy] = max(0.0, cash - cost)
        s.update(adet=qty, tutar=round(cost, 2), risk=round(qty * per, 2), pos_pct=round(cost / eq * 100, 1),
                 risk_pct_gercek=round(qty * per / eq * 100, 2), ccy=ccy, komisyon=kom, nakit_eksik=round(max(0, cost - cash), 2))
        cards.append(s); used.add(k); per_m[s["piyasa"]] = per_m.get(s["piyasa"], 0) + 1
    u = lambda c: "TL" if c == "TL" else "$"
    L = [f"Sermaye ≈ {tr(eq_usd * o.usdtry, 0)} TL ({tr(eq_usd, 0)} $) · açık pozisyon: {', '.join(opened) or 'yok'} · boş slot: {slots}"]
    if br < 1: L[0] += f" · 🧯 fren: sistem zirveden %{tr(dd * 100, 1)} aşağıda, " + ("yeni işlem yok, önce gözden geçir" if br == 0 else f"boyut x{tr(br)}")
    if nodata: L[0] += f" · fiyat verisi yok, giriş fiyatı kullanıldı: {', '.join(nodata)}"
    if S.get("askida"): L[0] += " · ⏸ askıda: " + "; ".join(f"{k.replace('|', ' ')} ({v})" for k, v in S["askida"].items())
    hv = S.get("hava", {})
    def lvl(m, v):
        if "Uygun" in v["hava"]: return ""
        sym = v.get("sembol", m).replace(".IS", "").replace("=F", "")
        if "Zayıf" in v["hava"] and v.get("dikkatli_seviye"): return f" (Dikkatli için {sym} > {tr(v['dikkatli_seviye'])})"
        return f" (Uygun için {sym} > {tr(v['uygun_seviye'])})" if v.get("uygun_seviye") else ""
    L.append("Hava: " + " · ".join(f"{m} {v['hava']}{lvl(m, v)}" for m, v in hv.items() if m in mk))
    if pahali: L.append(f"Komisyon yüzünden elenen: {', '.join(pahali)}")
    if not cards:
        L.append("\n**Bugün kural geçen işlem yok.**")
        nxt = []
        for m, v in hv.items():
            if m not in mk or "Uygun" in v["hava"]: continue
            rg = "1" if "Zayıf" in v["hava"] else "2"; ac = v.get("acilan", {}).get(rg, [])
            if ac: nxt.append(f"{m} {'Dikkatli' if rg == '1' else 'Uygun'} olursa açılan: " + ", ".join(ac))
        if nxt: L.append("Sıradaki: " + " · ".join(nxt))
    for i, c in enumerate(cards, 1):
        U = u(c["ccy"])
        L.append(f"\n**{i}) {c['sym'].replace('.IS', '')} · {c['piyasa']} · {c['ad']}** ({c['hava']})")
        if c["emir_tipi"] == "stop":
            L.append(f"Emir: ALIŞ-STOP {tr(c['giris'])} {U} (stop-limit, limit {tr(c['giris'] * 1.003)}) · yalnızca sonraki seans, tetiklenmezse iptal")
        else:
            L.append(f"Emir: LİMİT ALIŞ {tr(c['giris'])} {U} · açılıştan önce gir, açılış daha düşükse oradan dolar · dolmazsa gün sonu iptal")
        L.append(f"Stop: {tr(c['stop'])} {U} (zarar-durdur, iptal edene kadar geçerli)")
        if c.get("t1"):
            L.append(f"Hedef 1: {tr(c['t1'])} {U} → yarısını sat, stopu giriş fiyatına çek · Hedef 2: {tr(c['t2'])} {U} · en geç {c['sure_gun']} işlem günü")
        else:
            L.append(f"Çıkış: günlük kapanış 5 günlük ortalamanın (bugün {tr(c['sma5'])}) üstüne çıkınca ertesi açılışta sat · en geç {c['sure_gun']} işlem günü")
        q = tr(c["adet"], 0 if c["ccy"] == "TL" else 3)
        L.append(f"Miktar: {q} adet ≈ {tr(c['tutar'], 0)} {U} (portföyün %{tr(c['pos_pct'], 0)}'i) · stop olursa kayıp ≈ {tr(c['risk'], 0)} {U} (%{tr(c['risk_pct_gercek'], 1)})")
        if c["komisyon"]: L.append(f"Komisyon: gidiş-dönüş {tr(c['komisyon'])} $ (riskin %{tr(c['komisyon'] / c['risk'] * 100, 0)}'i)")
        if c["nakit_eksik"] > 0:
            L.append(f"⚠️ {c['ccy']} nakit yetmiyor: {tr(c['nakit_eksik'], 0)} {U} eksik" + (f" (≈ {tr(c['nakit_eksik'] * o.usdtry, 0)} TL çevir)" if c["ccy"] == "USD" else ""))
        L.append(f"Geçmiş: {c['kanit']}")
    allw = [x for x in S.get("tetik_listesi", []) if x["piyasa"] in mk]
    w = [x for x in allw if x.get("aktif", True)][:3]; prep = [x for x in allw if not x.get("aktif", True)][:3]
    if w:
        L.append("\n**Tetik listesi (emir bekletilebilir):** " + "; ".join(f"{x['sym'].replace('.IS', '')} {tr(x['tetik'])} üstü → al, stop {tr(x['stop'])}" for x in w))
    if prep:
        def need(x):
            v = hv.get(x["piyasa"], {}); k = "dikkatli_seviye" if x.get("gerekli_hava", 2) == 1 else "uygun_seviye"
            return f"{v.get('sembol', '').replace('.IS', '')} > {tr(v[k])}" if v.get(k) else "hava dönünce"
        L.append("**Hazırlık (hava dönünce emre dönüşür):** " + "; ".join(f"{x['sym'].replace('.IS', '')} zirveye {tr(x['mesafe_atr'], 1)} ATR, tetik {tr(x['tetik'])}" for x in prep)
                 + f" · koşul: {need(prep[0])}")
    r = [x for x in S.get("tepki_radari", []) if x["piyasa"] in mk][:3]
    if r:
        L.append("**Tepki radarı:** " + "; ".join(f"{x['sym'].replace('.IS', '')} {tr(x['bolge'])} altına sert inerse sinyal (şu an %{tr(x['uzaklik_pct'], 1)} uzakta)" for x in r))
    print("\n".join(L))
    if o.json: json.dump(cards, open(o.json, "w"), ensure_ascii=False, indent=1, default=float)

if __name__ == "__main__": main()

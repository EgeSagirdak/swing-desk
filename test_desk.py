import json, os, subprocess, sys, tempfile, unittest
import numpy as np, pandas as pd
import desk as D, skeptic as K, size as Z

def series(n=600, seed=1, drift=0.0005):
    r = np.random.default_rng(seed); c = 100 * np.exp(np.cumsum(r.normal(drift, 0.015, n))); o = c * (1 + r.normal(0, 0.004, n))
    return pd.DataFrame(dict(open=o, high=np.maximum(o, c) * 1.006, low=np.minimum(o, c) * 0.994, close=c, volume=r.integers(1e6, 3e6, n).astype(float)),
                        index=pd.bdate_range("2020-01-01", periods=n))

def cell(mean, n=600, seed=0):
    r = np.random.default_rng(seed)
    return pd.DataFrame(dict(R=r.normal(mean, 1.2, n), costR=0.03, date=pd.date_range("2020-01-01", "2026-06-01", periods=n), sym=[f"S{i % 60}" for i in range(n)]))

class T(unittest.TestCase):
    def test_luck_bar(self): self.assertAlmostEqual(K.luck_bar(10000), 3.86, 2); self.assertEqual(K.luck_bar(1), 0)
    def test_cluster_t_penalises_copies(self):
        d = cell(0.15); t, _ = K.cluster_t(d.R, d.date); x = pd.concat([d] * 9); t9, _ = K.cluster_t(x.R, x.date)
        self.assertAlmostEqual(t, t9, 6)                       # aynı işlemi 9 kez saymak kanıtı artırmaz
    def test_judge_yes_and_no(self):
        self.assertEqual(K.judge(cell(0.4), 200)["tier"], "KANITLI"); self.assertEqual(K.judge(cell(0.0), 200)["tier"], "RED")
        self.assertEqual(K.judge(cell(0.4), 200, leak=1)["tier"], "RED")
        self.assertEqual(K.judge(cell(0.4), 10 ** 15)["tier"], "DENEME" if K.judge(cell(0.4), 200)["t"] < K.luck_bar(10 ** 15) else "KANITLI")
    def test_judge_one_symbol_wonder(self):
        d = cell(-0.05); d.loc[d.sym == "S1", "R"] = 30.0; self.assertEqual(K.judge(d, 10)["tier"], "RED")
    def test_lookahead_clean_and_caught(self):
        fx = {f"A{i}": D.feats(series(seed=i)) for i in range(6)}; self.assertEqual(K.lookahead(fx)[0], 0); old = D.regime
        try:
            D.regime = lambda f: (f.close.shift(-1) > f.close).astype(int)
            self.assertGreater(K.lookahead(fx)[0], 0)
        finally: D.regime = old
    def test_bad_trade(self):
        f = series(); e = f.index[310]; self.assertIsNone(K.bad_trade(f, 300, e, "BIST"))
        g = f.copy(); g.iloc[305:, :4] /= 2; self.assertEqual(K.bad_trade(g, 300, e, "BIST"), "veri"); self.assertIsNone(K.bad_trade(g, 300, e, "stock"))
        h = f.copy(); h.iloc[301, :4] = h.close.iloc[300] * 1.0999; self.assertEqual(K.bad_trade(h, 300, e, "BIST"), "tavan")
    def test_trials_append_once(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.csv"); self.assertEqual(K.count_trials(p, 80, "x"), 80); self.assertEqual(K.count_trials(p, 80, "y"), 80)
    def test_drift(self):
        al = {"PULLBACK|ETF|1": dict(avgR=0.3)}; row = dict(status="kapandı", setup="PULLBACK", sym="XLV", R=-1.05)
        self.assertEqual(K.drift([row] * 7, al), {}); self.assertIn("PULLBACK|ETF", K.drift([row] * 8, al))
    def test_brake_and_drawdown(self):
        self.assertEqual([Z.brake(x) for x in (0, .049, .05, .1, .15, .4)], [1, 1, .5, .25, 0, 0])
        self.assertAlmostEqual(Z.drawdown(900, [100, -200], 0), 200 / 1100); self.assertAlmostEqual(Z.drawdown(950, [], -50), 0.05)
        self.assertEqual(Z.drawdown(1100, [100], 0), 0); self.assertEqual(Z.money("-10USD,100TL", 50), [-10, 2])
    def test_size_cli(self):
        sig = dict(sinyaller=[dict(sym="THYAO.IS", piyasa="BIST", setup="BREAKOUT", ad="x", hava="🟢 Uygun", emir_tipi="stop", giris=100.0, stop=92.0, t1=116.0, t2=132.0,
                   sma5=99, sure_gun=20, kapanis=99, atr=4, tarih="2026-12-25", risk_pct=2.0, kanit="k", score=1)], hava={}, tetik_listesi=[], tepki_radari=[])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "signals.json"); json.dump(sig, open(p, "w")); json.dump(dict(semboller={"NVDA": dict(c=100.0)}), open(os.path.join(d, "snapshot.json"), "w"))
            def run(*x):
                j = os.path.join(d, "k.json"); r = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "size.py"), p, "--tl", "50000", "--usd", "0", "--usdtry", "50", "--json", j, *x], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr); return json.load(open(j)), r.stdout
            a, _ = run(); self.assertEqual(a[0]["adet"], 125)                                   # %2 risk = 1000 TL / 8
            b, t = run("--sonuc=-80USD"); self.assertIn("fren", t); self.assertEqual(b[0]["adet"], 62)
            c, t = run("--sonuc=-200USD"); self.assertEqual(c, []); self.assertIn("yeni işlem yok", t)
            e, _ = run("--poz", "NVDA:5:100"); self.assertEqual(e[0]["adet"], 187)               # açık pozisyon sermayeye dahil

    def test_us_commission(self):
        base = dict(sym="XLV", piyasa="ABD", setup="PULLBACK", ad="x", hava="🟡", emir_tipi="stop", giris=100.0, stop=96.0, t1=106.0, t2=112.0, sma5=99, sure_gun=15, kapanis=99, atr=2, tarih="2026-12-25", risk_pct=1.0, kanit="k")
        with tempfile.TemporaryDirectory() as d:
            p, j = os.path.join(d, "signals.json"), os.path.join(d, "k.json"); here = os.path.dirname(os.path.abspath(__file__))
            for usd, score, n in ((1200, 0.30, 0), (20000, 0.30, 1), (1200, 0.60, 1)):
                json.dump(dict(sinyaller=[dict(base, score=score)], hava={}, tetik_listesi=[], tepki_radari=[]), open(p, "w"))
                r = subprocess.run([sys.executable, "-I", os.path.join(here, "size.py"), p, "--tl", "0", "--usd", str(usd), "--usdtry", "50", "--json", j], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(len(json.load(open(j))), n, (usd, score))

if __name__ == "__main__": unittest.main()

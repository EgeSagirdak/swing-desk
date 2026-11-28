# swing-desk

Ege'nin swing masası. Günde 3 kez (GitHub Actions) BIST 100, S&P 500, Nasdaq favorileri, altın ve kripto için günlük veriyi çeker, 4 setup'ı tarar ve `out/signals.json` yazar. Claude raporları bu dosyayı okur, Defterdeki nakde göre lot hesaplar (`size.py`).

- **Setup'lar:** Zirve kırılımı, trend içi geri çekilme, sert düşüş tepkisi, trend içi kısa düşüş (`desk.py`).
- **Hava (rejim):** her piyasa kendi endeksiyle ölçülür (XU100, SPY, BTC, altın). Hava işlemi kilitlemez; hangi setup'ın ve ne kadar riskin kullanılacağını `rules.json` belirler.
- **Kanıt:** `rules.json` her cumartesi 15 yıllık backtest ile yeniden üretilir. Bir setup yalnızca 2020 öncesi ve 2020 sonrası (görülmemiş dönem) iki dönemde de pozitifse izinli olur (`out/backtest.md`).
- **Karne:** verilen her sinyal sonraki verilerle otomatik puanlanır (`out/scoreboard.md`).
- Kişisel veri (nakit, pozisyon) bu repoda tutulmaz; Claude Docs'taki Trading Defteri'ndedir.

Elle çalıştırma: Actions → desk → Run workflow (backtest: true).

# swing-desk

Ege'nin swing masası. Günde 3 kez (GitHub Actions) BIST 100, S&P 500, Nasdaq favorileri, altın ve kripto için günlük veriyi çeker, 4 setup'ı tarar ve `out/signals.json` yazar. Claude raporları bu dosyayı okur, Defterdeki nakde göre lot hesaplar (`size.py`).

- **Setup'lar:** Zirve kırılımı, trend içi geri çekilme, sert düşüş tepkisi, trend içi kısa düşüş (`desk.py`).
- **Hava (rejim):** her piyasa kendi endeksiyle ölçülür (XU100, SPY, BTC, altın). Hava işlemi kilitlemez; hangi setup'ın ve ne kadar riskin kullanılacağını `rules.json` belirler.
- **Kanıt:** `rules.json` her cumartesi 15 yıllık backtest ile yeniden üretilir. Bir setup yalnızca 2020 öncesi ve 2020 sonrası (görülmemiş dönem) iki dönemde de pozitifse izinli olur (`out/backtest.md`).
- **Skeptic (`skeptic.py`):** izin alan her hücreyi çürütmeye çalışır: ay bazında kümelenmiş t, şans eşiği, 3 kat maliyet, en iyi hisse hariç sonuç, geleceği görme testi, bozuk veri/tavan temizliği. KANITLI = tam risk, DENEME = en fazla %1 risk, RED = kart yok (`out/skeptic.md`). Eşikler sonuca bakılarak gevşetilmez.
- **Deneme sayacı:** kural kodu her değiştiğinde `out/trials.csv` büyür, şans eşiği yükselir. Satır silinmez.
- **Askı:** canlı karne backtestin belirgin altına düşerse (en az 8 kapanan işlem) setup kendiliğinden durur.
- **Düşüş freni (`size.py`):** sistem zirveden %5 / %10 / %15 aşağıdaysa boyut yarım / çeyrek / sıfır.
- **Karne:** verilen her sinyal sonraki verilerle otomatik puanlanır (`out/scoreboard.md`).
- Kişisel veri (nakit, pozisyon) bu repoda tutulmaz; Claude Docs'taki Trading Defteri'ndedir.

Elle çalıştırma: Actions → desk → Run workflow (backtest: true).

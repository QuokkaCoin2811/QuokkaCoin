# QuokkaCoin — Çok Ajanlı Kripto Komitesi

Altı Claude ajanının birlikte karar verdiği bir kripto **spot** alım sistemi. Sadece long pozisyon açar, kaldıraç kullanmaz. **Şu an yalnızca sanal parayla (paper trading) çalışır.**

> ⚠️ Yatırım tavsiyesi değildir. Yapay zekâ piyasayı garanti yenmez. Sosyal medyadaki "bir gecede 12 kat" iddiaları gerçekçi değildir. Gerçek paraya geçmeden önce haftalarca sanal sonuç toplayın.

## Ajanlar

| # | Ajan | Görev |
|---|---|---|
| 1 | **Tarayıcı** (`scanner`) | Hacme göre ilk 40 USDT paritesini göstergelerle tarar, en fazla 3 aday seçer |
| 2 | **Analist** (`analyst`) | Adayın göstergelerini, son 48 mumu ve BTC durumunu yorumlar; yön ve güven verir |
| 3 | **Çıkış planlayıcı** (`exit_planner`) | Stop-loss, kâr al ve maksimum tutma süresini belirler |
| 4 | **Risk yöneticisi** (`risk_manager`) | Portföy ve korelasyona bakarak pozisyon büyüklüğü önerir |
| 5 | **Şeytanın avukatı** (`skeptic`) | İşleme karşı en güçlü itirazları bulur |
| 6 | **Yönetici** (`manager`) | Hepsini tartıp nihai AL/GEÇ kararını verir |

Ajanların **üstünde** kodla yazılmış sert kurallar vardır (`quokka/config.py` → `RiskLimits`). Ajanlar bu kuralları değiştiremez:

- Tek pozisyon en fazla portföyün **%10**'u
- Stop tetiklenirse kayıp en fazla portföyün **%1**'i
- En fazla **4** açık pozisyon
- Gün içinde **%3** zararda yeni işlem açılmaz
- Ödül/risk oranı en az **1.5**, stop mesafesi en fazla **%12**
- Stop-loss, kâr al ve süre dolumu Claude'a sorulmadan kodla uygulanır

## Kurulum

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...      # https://console.anthropic.com
```

Borsa verisi Binance'in halka açık API'sinden okunur. Sadece okuma yapıldığı için borsa API anahtarı gerekmez.

## Çalıştırma

```bash
# Hiçbir anahtar/internet olmadan akışı denemek (sentetik piyasa + sahte ajanlar)
python -m quokka.main --demo --mock --loop 1 --cycles 5

# Gerçek piyasa verisi + gerçek Claude ajanları, tek döngü
python -m quokka.main

# Saatte bir sürekli çalıştır
python -m quokka.main --loop 60

# Sanal portföy raporu
python -m quokka.main --report
```

Tüm kararlar gerekçeleriyle birlikte `data/decisions.jsonl` dosyasına, portföy ise `data/portfolio.json` dosyasına yazılır.

## Oran karşılaştırma aracı (Singbet / SBOBET)

`oranlar/` klasöründeki araç, önümüzdeki saatlerde başlayacak futbol maçları için Singbet ve SBOBET oranlarını [OddsPapi](https://oddspapi.io) üzerinden çeker, iki siteyi karşılaştırır ve Pinnacle'ı ölçü alarak **adil orandan yüksek** (beklenen kârı pozitif) oranları işaretler. Ek paket gerektirmez.

```bash
# .env dosyasına anahtarı ekleyin (bu dosya GitHub'a gönderilmez)
echo "ODDSPAPI_KEY=anahtarınız" >> .env

python -m oranlar                 # önümüzdeki 12 saat, iki sitede ortak maçlar
python -m oranlar --saat 6        # önümüzdeki 6 saat
python -m oranlar --tek-site      # tek sitede oranı olan maçları da göster
python -m oranlar --hepsi         # ana çizgiler dışındaki tüm çizgiler
python -m oranlar --esik 2        # yalnız beklenen kârı %2'den büyük olanları işaretle
python -m oranlar --gun yarin --ortak   # yarının bülteni: iki sitenin aynı tarafı favori gördüğü bahisler
python -m oranlar --gun 2026-12-01      # belirli bir günün bülteni (Türkiye saati)
```

### iddaa değer avcısı (`--iddaa`)

```bash
python -m oranlar --iddaa --gun bugun              # bugünün iddaa bülteni
python -m oranlar --iddaa --gun yarin --kasa 1000  # bütçeye göre bahis başına önerilen tutar
python -m oranlar --iddaa --keskin pinnacle        # yalnız Pinnacle ile (daha az API isteği)
```

iddaa bültenini (Nesine'nin herkese açık bülteni, anahtar gerekmez) Pinnacle, Singbet ve SBOBET'in payı çıkarılmış "adil" olasılıklarıyla karşılaştırır. Maç sonucu, çifte şans, ilk yarı ve alt/üst (1.5/2.5/3.5) bahislerinde **iddaa oranı × adil olasılık > 1** olan, yani beklenen değeri pozitif bahisleri listeler.

- Bu bahisler **tekli** oynanmak içindir; kupon yapılırsa avantaj kaybolur. MBS'si 1'den büyük olanlar tekli oynanamaz.
- `--kasa` verilirse tutar çeyrek Kelly ile hesaplanır ve bahis başına bütçenin %2'sini geçmez.
- Bulunan her bahis `data/deger_kayit.csv` dosyasına eklenir; maçtan sonra `sonuc` sütununu doldurarak gerçekten avantaj olup olmadığını zamanla ölçebilirsiniz.
- iddaa genelde %15–20 pay aldığı için çoğu gün liste boş çıkar. Bu normaldir: "oynanacak bahis yok" da bir sonuçtur.
- Çalıştırma, bülteninde iddaa maçı bulunan turnuva sayısına göre yaklaşık 1 + 3 × (turnuva/5) API isteği harcar.

### Beş kurallı süzgeç: gol ve maç sonucu (`--kurallar`)

```bash
python -m oranlar --kurallar --gun bugun                         # yalnız Pinnacle ile (~6 istek)
python -m oranlar --kurallar --gun bugun --keskin pinnacle,singbet,sbobet
```

iddaa'nın 1.5 / 2.5 / 3.5 Alt/Üst, maç sonucu (MS) ve çifte şans (ÇŞ) bahislerini sırayla beş kuraldan geçirir:

1. **Ana çizgi:** keskin sitelerde iki tarafın oranının birbirine en yakın olduğu çizgi. Gol için Alt/Üst çizgisi (piyasanın beklediği gol sayısı), maç sonucu için Asya handikabı (favorinin kaç gol farkla kazanması beklendiği).
2. **Uzaklık:**
   - Gol: iddaa çizgisi ana çizgiden en az 0,5 uzak olmalı. Ana çizgi büyükse Üst, küçükse Alt seçilir (ana çizgi 3 → 2.5 Üst; ana çizgi 2 → 2.5 Alt; ana çizgi 2.5–2.75 → 2.5 oynanmaz).
   - Maç sonucu: favori net olmalı. Handikap 0,75 veya daha fazlaysa favorinin MS'i ve çifte şansı, 0,25–0,5 ise yalnız çifte şansı (beraberlik riski) aday olur; handikap 0 ise maç geçilir.
3. **Yön:** bahsin adil olasılığı günün ilk ölçümünden bu yana en az 1 puan düşmüşse elenir (oklar ters).
4. **Değer:** iddaa oranı × adil olasılık − 1 en az −%12 olmalı (iddaa'nın olağan payından az pahalı).
5. **Kupon:** tekli ya da en fazla 2 maç. MBS 3 olan maçlar bu kurala göre oynanmaz.

Çıktıda gol ve maç sonucu için ayrı ayrı kaç maçın hangi kuralda elendiği ve kuralları geçen bahisler (iddaa oranı, adil oran, ihtimal, değer, ana çizgi, beklenen gol, MBS, yön) yazar. Oran hareketi için günün ilk ölçümü `data/kurallar_ilk_olcum.json` dosyasında saklanır: **sabah bir kez, maçlardan 1–2 saat önce bir kez daha** çalıştırın. İlk çalıştırmada yön "⚪ ilk ölçüm" görünür.

Çıktıdaki kısaltmalar: **MS** maç sonucu, **İY** ilk yarı, **AH** Asya handikapı (ev sahibine göre), **A/Ü** alt/üst gol, **İY/MS** ilk yarı/maç sonucu, **BD** beklenen değer (1 birimlik bahiste ortalama kâr/zarar). Sonuçlar `data/oranlar_*.json` dosyasına da yazılır.

Notlar:
- Ücretsiz OddsPapi planı ayda 250 istek verir ve canlı (oynanan maç) oranlarını kapsamaz. Bir çalıştırma genelde 5–15 istek harcar; çıktının sonunda sayısı yazar.
- Pinnacle'da karşılığı olmayan pazarlarda (ör. İY/MS) adil oran hesaplanamaz.
- Hiçbir oran kazancı garanti etmez. "DEĞERLİ" işareti yalnızca oranın piyasa ortalamasına göre yüksek olduğunu gösterir.

## Maliyet

Varsayılan model `claude-opus-5-5`, efor `medium`. Her aday için 5, tarayıcı için 1 çağrı yapılır. Döngü başına en fazla yaklaşık 16 çağrı eder. Saatlik çalışmada token maliyetini ilk günlerde takip edin. Model ve efor `quokka/config.py` içinden değiştirilebilir.

## Yol haritası

- [ ] Geçmiş veride backtest (LLM çağrılarını önbelleğe alarak)
- [ ] Analiste haber/duyarlılık verisi (web search aracı)
- [ ] Telegram bildirimi
- [ ] Gerçek emir: Binance testnet → küçük bütçe (ayrı onay ve limitlerle)

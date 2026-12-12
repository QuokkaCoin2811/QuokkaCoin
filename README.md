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

### Beş kurallı gol süzgeci (`--kurallar`)

```bash
python -m oranlar --kurallar --gun bugun                         # yalnız Pinnacle ile (~6 istek)
python -m oranlar --kurallar --gun bugun --keskin pinnacle,singbet,sbobet
```

Varsayılan olarak iddaa **2.5 Üst**, **2.5 Alt** ve **Maç Sonucu** (favori: MS 1 ya da MS 2; Kural 2 = Pinnacle'a göre kazanma ihtimali en az %60, beraberlik oynanmaz) bahislerini üç ayrı bölümde tarar; her bölümün kuponu ve günlük eşiği (`kurallar_son_esik_ms.json`) ayrıdır (`--sadece-ust` ile yalnız 2.5 Üst, `--tum-gol` ile 1.5 / 2.5 / 3.5 Alt ve Üst bahislerinin hepsi). Bahisler sırayla beş kuraldan geçer; Kural 2, 2.5 Üst için ana çizginin en az 3, 2.5 Alt için en çok 2 olması demektir. Kural 4'ün otomatik eşiği her bahis için ayrı hesaplanır ve ayrı kilitlenir (2.5 Üst: `kurallar_son_esik.json`, 2.5 Alt: `kurallar_son_esik_25_alt.json`); Alt eklemek Üst eşiğini değiştirmez:

**Gece maçları için erken bakış** (`--erken`): `python -m oranlar --kurallar --gun yarin --pencere 00:00-09:00 --erken` gece yarısından sonraki maçlara kadrolar açıklanmadan bakar. Beş kuralı geçenler ⭐ yerine 🌙 **aday** diye işaretlenir. Yön kuralı sıkıdır: daha önce alınmış bir ölçüm şarttır ve olasılık yarım puandan fazla düşmüşse maç elenir (oran hareketi, beklenmedik kadro haberlerinin en iyi göstergesidir). Eşik o günün bülteninden hesaplanır ama kilitlenmez. Yön karşılaştırması için aynı komut sabah bir kez çalıştırılır.

**Gündüz erken bakış** (`--gun bugun --pencere 12:40-23:59 --erken --mbs-kupon`): aynı sıkı kurallarla günün kalan maçlarına öğlen bakar; geçenler ☀️ **aday** diye işaretlenir. Sabah kilitlenen günün eşiklerini yalnız okur ve ölçüm dosyasına hiçbir şey yazmaz, yani günün normal taramaları (özellikle 2.5 Üst) erken bakış hiç yapılmamış gibi aynı kalır. ☀️ adaylar kendi saat taramasında teyit edilir (⭐ olur ya da ters döner).

**Alt lig bölümü** (`--alt-lig`): 3. lig ve altı maçlar (ör. İngiltere National League, League One/Two, İspanya alt ligleri hariç) ana taramaya hiç karışmaz; aynı komut `--alt-lig` ile ayrı çalıştırılır ve **yalnız** bu maçları ⬇️ ALT LİG başlığıyla tarar. Genç ve kadın maçları yine taranmaz; İspanya Primera Federación, Segunda Federación ve Tercera División kullanıcı isteğiyle alt lig bölümünden de çıkarıldı (`ALT_LIG_HARIC`). Kendi günlük eşikleri ve ilk ölçümü vardır (`data/altlig_*` dosyaları), bu yüzden ana taramanın 2.5 Üst / 2.5 Alt / MS eşikleri, yön ölçümleri ve ⭐'ları değişmez. Pinnacle'ın bu liglerdeki limiti düşük olduğundan sonuçları ayrı değerlendirip düşük tutarla oynamak gerekir. Her `--alt-lig` çalışması 1 API isteği harcar.

**💎 GÜÇLÜ ⭐** (kullanıcı isteği 12 Aralık): ⭐ kurallarına dokunmayan ek bir işaret. Beş kuralı geçmiş bir bahis ayrıca (a) değeri günün kilitli eşiğinden en az 2 puan iyiyse, (b) Pinnacle olasılığı günün ilk ölçümünden en az +2 puan artmışsa ve (c) MBS 1 ise 💎 alır (`kurallar.guclu_mu`, `GUCLU_*` sabitleri). Amaç, aynı oranda tutma ihtimali daha yüksek olanları ayırmak; değer yine eksi olabilir. Raporda her bölümün ⭐ tablosunun altında `💎 GÜÇLÜ ⭐: …` satırı basılır.

**Piyango kuponu** (`python -m oranlar.piyango --gun bugun --gunler 3`, kullanıcı isteği 11 Aralık): 100 TL ile 25.000.000 TL hedefleyen (toplam oran ≥ 250.000) tek bir kombine kupon. Cuma günü Cuma–Pazar, Pazartesi günü Pazartesi–Çarşamba maçlarından kurulur. Varsayılan tür (`--tur iki-yari`, kullanıcı isteği): her maçta belirgin favori takımın (Pinnacle kazanma ihtimali ≥ %60) **her iki yarıda gol atar** bahsi (Nesine pazar 295 ev sahibi / 296 deplasman); olasılık Pinnacle MS ve 2.5 A/Ü oranlarından Poisson ile türetilir (ilk yarı payı %45). `--tur serbest` ile MS, Çifte Şans ve 2.5 Alt/Üst arasından seçilir. Ana lig iddaa maçlarından (3. lig/genç/kadın hariç) her maçtan en fazla bir bahis alınır; hedef orana ulaşan kombinasyonlar arasından Pinnacle'a göre tutma ihtimali en yüksek olan dinamik programlamayla bulunur (`--tutar`, `--kazanc`, `--en-fazla` ile değiştirilebilir). Her bahisin değeri eksi olduğundan kupon uzun vadede kaybettirir; tutma ihtimali yüz binlerde birdir, piyango bileti gibidir. Kupon `data/piyango_YYYY-AA-GG.json` dosyasına yazılır; ana taramanın eşik ve ölçüm dosyalarına dokunmaz. 1 API isteği harcar.

**Kadro durumu** (`--kadro --gun bugun --pencere 22:45-23:00`): PitchAPI'den aralıktaki maçların ilk 11'inin resmen açıklanıp açıklanmadığını gösterir (✅ iki kadro açık · 🟡 biri açık · ⏳ açıklanmadı · — veri yok / kapsam dışı). **Yalnız bilgidir**: kurallara, ⭐'lara, eşiklere ve yön ölçümüne hiçbir etkisi yoktur; ayrı komutla çalışır ve pinnapi kredisi harcamaz. PitchAPI yaklaşık 77 ligi kapsar (Şampiyonlar Ligi, Premier League, Championship, League One/Two, LaLiga, Serie B...); kapsam dışı liglerde kadro bilgisi yoktur.

**6. kural — kadro** (`--kadro-kurali`, kullanıcı isteği 8 Aralık; **9 Aralık'ta kullanıcı isteğiyle kaldırıldı**: günlük taramalarda bayrak artık verilmiyor, kod yalnız isteğe bağlı olarak duruyor): dilim taramalarında beş kuralı geçen maçın kadrosuna PitchAPI'den bakılır. Maç PitchAPI'nin kapsadığı bir ligdeyse ve iki takımın ilk 11'i resmen açıklanmadıysa (⏳/🟡) maç **⭐ olamaz** (`K6 kadro ⏳`); maçtan ~15 dk önce aynı tarama tekrarlanır. Kadrosu açık maçlar (✅) ve PitchAPI kapsamı dışındaki ligler (—) eskisi gibi değerlendirilir. Sabah ölçümünde ve ☀️/🌙 erken bakışlarda kullanılmaz; bayrak verilmezse tarama eskisiyle birebir aynıdır.

1. **Ana çizgi:** keskin sitelerde Üst ve Alt oranının birbirine en yakın olduğu gol çizgisi (piyasanın beklediği gol sayısı).
2. **Uzaklık:** iddaa çizgisi ana çizgiden en az 0,5 uzak olmalı. Ana çizgi büyükse Üst, küçükse Alt seçilir (ana çizgi 3 → 2.5 Üst; ana çizgi 2 → 2.5 Alt; ana çizgi 2.5–2.75 → 2.5 oynanmaz).
3. **Yön:** bahsin adil olasılığı günün ilk ölçümünden bu yana en az 1 puan düşmüşse elenir (oklar ters).
4. **Değer:** iddaa oranı × adil olasılık − 1, günün iddaa ortalamasından en az 3 puan iyi olmalı. Eşik her taramada otomatik hesaplanır (ör. ortalama −%19 ise eşik −%16); `--deger-esigi -10` ile elle de verilebilir. 0 ve üstü ✅, altı 🟡 işaretlenir.
5. **Kupon:** MBS kısıtı yok. Araç 2'li (toplam oran en az 1.95), 3'lü (en az 2.00) ve 15'li (en az 2.00) kupon kurar; aday maçlar kural 2 ve 3'ü geçenlerdir, oran eşiğini aşan en az pahalı kombinasyon seçilir (`--kupon 2:1.95,3:2.0,15:2.0`); iddaa'nın kuralı gereği kupondaki maç sayısı en az kupondaki en büyük MBS kadar olur.

Genç takım (U17–U23) ve kadın takımı maçları ile 3. lig ve daha alt ligler (ör. İngiltere League One/Two, National League, Isthmian; Almanya 3. Liga; İtalya Serie C; İspanya Primera/Segunda Federación, Tercera) taramalara alınmaz. Yalnız 1. ve 2. ligler ile kupa ve kıta turnuvaları taranır.

**pinnapi ile tarama (varsayılan):** `.env` dosyasında `PINNAPI_KEY` varsa `--kurallar` ve `--yogun` Pinnacle oranlarını [pinnapi.com](https://pinnapi.com)'dan alır. Tek istekle tüm maç öncesi futbol maçları ve bütün gol çizgileri geldiği için bir tarama **1 istek** eder (ücretsiz plan günde 100 istek). OddsPapi'ye dönmek için `--kaynak oddspapi`.

**En yoğun saatte tarama:**

```bash
python -m oranlar --yogun                                    # günün en kalabalık maç aralığı ve tarama saati (1 istek)
python -m oranlar --kurallar --gun bugun --pencere 17:40-18:30   # yalnız o aralıktaki maçlar (~4 istek)
python -m oranlar --kurallar --gun bugun --pencere 17:40-18:30 --mbs-kupon   # kupon boyutu MBS'ye göre
```

`--yogun`, iddaa'da 2.5 Alt/Üst oranı açık ve OddsPapi'de de bulunan maçları sayar; 60 dakikalık en kalabalık başlama aralığını ve tarama saatini (ilk maçtan 40 dk önce: kadrolar ~45 dk önce açıklanır, kupona ~35 dk kalır) yazar. Önerilen akış: sabah `--yogun`, ardından aynı `--pencere` ile bir ilk ölçüm (yön kuralı için), tarama saatinde ikinci ve asıl tarama. Günde yaklaşık 9 istek eder. `--mbs-kupon` ile kupon boyutunu beş kuralı geçen maçların MBS'si belirler: MBS 3'lü maç varsa onu içeren 3'lü, MBS 1–2 ise 2'li kupon kurulur (oran alt sınırları aynı kalır). Kuponda beş kuralı geçen maçların yanında **⭐ olmalı** yazar; bunlar kuponun asıl maçlarıdır. pinnapi ile `--pencere --mbs-kupon` taramalarında ayrıca **⏳ teyitsiz kombine** önerilir: bu kümenin teyitli ⭐'ları, günün geri kalanında beş kuralı şu an geçen ama kadroları henüz açıklanmamış maçlarla birleştirilir (3'lü ve 4'lü, en az 2.00); kuralı geçen maç yoksa kupon yapılmaz. 2'li kupon 1.95'e ulaşmazsa (2.5 Üst oranları düşük olduğundan sık olur) aynı ⭐ maçlarla 3'lü denenir. Pencereli taramada maç az olduğu için otomatik eşik, son 7 günde kaydedilen eşikten alınır.

Çıktıda kaç maçın hangi kuralda elendiği ve kuralları geçen bahisler (iddaa oranı, adil oran, ihtimal, değer, ana çizgi, beklenen gol, MBS, yön) yazar. Oran hareketi için günün ilk ölçümü `data/kurallar_ilk_olcum.json` dosyasında saklanır: **sabah bir kez, maçlardan 1–2 saat önce bir kez daha** çalıştırın. İlk çalıştırmada yön "⚪ ilk ölçüm" görünür.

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

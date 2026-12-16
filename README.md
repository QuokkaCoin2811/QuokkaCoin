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

## Maliyet

Varsayılan model `claude-opus-5-5`, efor `medium`. Her aday için 5, tarayıcı için 1 çağrı yapılır. Döngü başına en fazla yaklaşık 16 çağrı eder. Saatlik çalışmada token maliyetini ilk günlerde takip edin. Model ve efor `quokka/config.py` içinden değiştirilebilir.

## Yol haritası

- [ ] Geçmiş veride backtest (LLM çağrılarını önbelleğe alarak)
- [ ] Analiste haber/duyarlılık verisi (web search aracı)
- [ ] Telegram bildirimi
- [ ] Gerçek emir: Binance testnet → küçük bütçe (ayrı onay ve limitlerle)

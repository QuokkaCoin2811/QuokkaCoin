# xLig Data — xG tabanlı maç simülasyonu

Model **skora değil gol pozisyonlarına (xG)** bakar ve her maçtan sonra takımların
hücum/savunma notunu günceller. Notlar + ev sahibi avantajı → gol beklentisi →
maç 100.000 kez simüle edilir.

```
Not → Güç → Saha → Beklenti
```

## Nasıl çalışır
1. **Not:** Her takımın bir hücum ve bir savunma notu var (başlangıçta lig ortalaması).
2. **Güç:** Her maçtan sonra, gerçekleşen xG ile modelin beklentisi karşılaştırılır;
   fark kadar notlar küçük adımlarla (`--ogrenme`, varsayılan 0,10) güncellenir.
3. **Saha:** Ev sahibi avantajı da veriden öğrenilir (çarpan, ~x1,1–1,2).
4. **Beklenti:** `λ_ev = lig_ort × ev_avantajı × hücum_ev × savunma_dep`,
   `λ_dep = lig_ort × hücum_dep × savunma_ev`. Goller Poisson dağılımıyla
   100.000 kez çekilir → galibiyet/beraberlik/mağlubiyet, 2,5 üst, KG var, en olası skorlar.

## Kullanım
```bash
pip install numpy
python simulate.py --ev Beşiktaş --dep Galatasaray --hafta 13 --kart kart.html
```
| Parametre | Açıklama |
|---|---|
| `--veri` | Maç verisi CSV (varsayılan `data/maclar.csv`) |
| `--hafta` | Sadece bu haftadan **önceki** maçlarla eğit |
| `--sim` | Simülasyon sayısı (varsayılan 100000) |
| `--ogrenme` | Not güncelleme hızı |
| `--gol-agirligi` | 0 = sadece xG, 1 = sadece gerçek skor, arası karışım |
| `--kart` | Paylaşıma hazır HTML kart üretir |

## Veri
`data/maclar.csv` biçimi:
```
hafta,ev,deplasman,ev_gol,dep_gol,ev_xg,dep_xg
1,Galatasaray,Fenerbahçe,2,1,1.85,0.94
```
> ⚠️ Repodaki `data/maclar.csv` **sentetik örnek veridir** (`data/ornek_veri_uret.py`
> ile üretildi), gerçek sonuçlar değildir. Gerçek analiz için kendi xG verinle değiştir
> (FBref, Sofascore, FotMob vb.).

## Geriye dönük test
```bash
python -m xlig.backtest          # mevcut ayarların skoru
python -m xlig.backtest --ara    # parametre araması
```
Her maç yalnızca kendinden önceki maçlarla tahmin edilir. Ayarlar 15 Ekim 2026 öncesi
maçlarda seçildi, sonrası (1.205 maç) doğrulama için ayrıldı.

| | Logloss | Brier | Favori isabeti |
|---|---|---|---|
| Eski ayarlar (doğrulama) | 0,9949 | 0,5935 | %51,0 |
| Ayar turu 1 (doğrulama) | 0,9903 | 0,5900 | %52,1 |
| **Oransal hata + ayar (doğrulama)** | **0,9838** | **0,5854** | **%52,2** |

Eski güncelleme hatayı log ölçeğinde hesaplıyordu; çarpık xG dağılımında bu, gol
beklentisini sistematik olarak düşürüyordu (maç başı toplam tahmin 2,49, gerçek 2,82).
Oransal hata ile tahmin 2,78'e çıktı. Varsayılanlar: `error="ratio"`, `learning_rate=0.12`,
`goal_weight=0.4`, `max_err=1.0`, `league_rate=0.2`.

### İlk yarı golü
`python bulten.py --ust25 0.65` 2,5 üst olasılığı %65 ve üstü olan maçları listeler (doğrulamada
tahmini %65 ve üstü olan 168 maçın %68'i 2,5 üst bitti; genel ortalama %53).

`python bulten.py --iy-gol 0.75` ilk yarıda gol olasılığı %75 ve üstü olan maçları listeler.
591 maçta (gol dakikaları PitchAPI olaylarından) gollerin %43,3'ü ilk yarıda atılmış, bu
yüzden `first_half_share=0.43`. Poisson modeli ilk yarı golünü yine ~5 puan düşük tahmin
ettiği için gösterilen olasılığa log-odds düzeltmesi (`HT_LOGIT_SHIFT`) uygulanır.
Ham tahmini %70 ve üstü olan maçların %78'inde ilk yarıda gol oldu (genel ortalama %74).
Dixon-Coles beraberlik düzeltmesi (`rho`) eklendi ama test edildiğinde iyileştirme
sağlamadı (model beraberliği zaten ortalamada doğru tahmin ediyor), bu yüzden varsayılanı 0.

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
| Yeni ayarlar (doğrulama) | 0,9903 | 0,5900 | %52,1 |

Yeni varsayılanlar: `goal_weight=0.2` (gerçek skora %20 ağırlık), `league_rate=0.2`.
Dixon-Coles beraberlik düzeltmesi (`rho`) eklendi ama test edildiğinde iyileştirme
sağlamadı (model beraberliği zaten ortalamada doğru tahmin ediyor), bu yüzden varsayılanı 0.

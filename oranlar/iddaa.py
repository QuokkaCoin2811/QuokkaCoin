"""iddaa bülteni (Nesine'nin herkese açık bülteni) ve OddsPapi maçlarıyla eşleştirme."""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone

BULTEN_URL = "https://bulten.nesine.com/api/bulten/getprebultenfull"
TR = timezone(timedelta(hours=3))

# Nesine pazar kimlikleri (MTID) ve sonuç numaraları (N)
MS, CIFTE_SANS, IY = 1, 3, 7
ALT_UST = {1.5: 11, 2.5: 12, 3.5: 13}  # N=1 Alt, N=2 Üst

_ATILACAK = r"\b(fc|afc|cf|sc|cd|ca|fk|if|united|utd|city|town|club|calcio|ac|sv|vfb|vfl|de|the|bk|sk)\b"


_BULTEN: list[dict] | None = None


def bulten_cek() -> list[dict]:
    """Bülteni bir kez indirir (aynı çalışmada önbellekten); zaman aşımında 3 kez dener."""
    global _BULTEN
    if _BULTEN is not None:
        return _BULTEN
    istek = urllib.request.Request(BULTEN_URL, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"})
    for deneme in range(3):
        try:
            with urllib.request.urlopen(istek, timeout=60) as yanit:
                _BULTEN = json.loads(yanit.read().decode("utf-8"))["sg"]["EA"]
                return _BULTEN
        except (TimeoutError, OSError):
            if deneme == 2:
                raise
    return []


def futbol(etkinlikler: list[dict], gun) -> list[dict]:
    """Bültenden belirli bir günün futbol maçlarını döndürür (gun: date)."""
    d = gun.strftime("%d.%m.%Y")
    return [e for e in etkinlikler if e.get("TYPE") == 1 and e.get("D") == d]


def pazar(e: dict, mtid: int, sov: float | None = None) -> dict[int, float]:
    """Açık oranlar {N: oran}. iddaa'da 1.00 kapalı demektir, atlanır."""
    for m in e.get("MA", []):
        if m["MTID"] == mtid and (sov is None or abs(m["SOV"] - sov) < 1e-9):
            return {o["N"]: o["O"] for o in m["OCA"] if o["O"] and o["O"] > 1}
    return {}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", " ", s)          # tire, nokta, parantez kelimeleri ayırır
    s = re.sub(_ATILACAK, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def benzerlik(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if a.split()[0] == b.split()[0] or a in b or b in a:
        r = max(r, 0.85)
    return r


_YAS_GRUBU = re.compile(r"\b(u ?\d{2}|ii|b|reserves?|women|kadın|youth)\b|\(k\)", re.I)


_GENC_KADIN = re.compile(r"\bu ?(1[5-9]|2[0-3])\b|\(k\)|\bwomen\b|\bkadın\b|\bfemenin?[oa]?\b", re.I)


def genc_ya_da_kadin(*isimler: str) -> bool:
    """U19/U21/U23 gibi yaş grubu ya da kadın takımı maçı mı? (taramalardan çıkarılır)"""
    return any(_GENC_KADIN.search(i or "") for i in isimler)


def eslesme_puani(mac: dict, e: dict) -> float:
    """OddsPapi maçı ile iddaa etkinliğinin benzerliği: saat eşitse 0,3 + iki takım adı benzerliği.

    Başlama saati 30 dakikadan fazla farklıysa ya da yalnız birinde genç/rezerv/kadın takımı
    işareti (U21, II, B, Women...) varsa eşleşme sayılmaz.
    """
    bas = datetime.fromisoformat(mac["startTime"].replace("Z", "+00:00")).astimezone(TR)
    try:
        iddaa_bas = datetime.strptime(f"{e['D']} {e['T']}", "%d.%m.%Y %H:%M").replace(tzinfo=TR)
        if abs((bas - iddaa_bas).total_seconds()) > 30 * 60:
            return 0.0
    except (KeyError, ValueError):
        pass
    for op, ia in ((mac["participant1Name"], e["HN"]), (mac["participant2Name"], e["AN"])):
        if bool(_YAS_GRUBU.search(op)) != bool(_YAS_GRUBU.search(ia)):
            return 0.0
    return ((e["T"] == bas.strftime("%H:%M")) * 0.3 + benzerlik(mac["participant1Name"].strip(), e["HN"])
            + benzerlik(mac["participant2Name"].strip(), e["AN"]))


def eslestir(mac: dict, etkinlikler: list[dict], esik: float = 1.5):
    """OddsPapi maçını (participant1Name/2Name/startTime) iddaa etkinliğine eşler."""
    if not etkinlikler:
        return None
    en_iyi = max(etkinlikler, key=lambda e: eslesme_puani(mac, e))
    return en_iyi if eslesme_puani(mac, en_iyi) >= esik else None


# Kullanıcı isteği: 3. lig ve altı taranmaz (yalnız 1. ve 2. ligler + kupalar/kıta turnuvaları).
# "League 1/2" ve "National League" adları ülkeye göre farklı seviyede olduğu için ülkeyle birlikte yazıldı.
_ALT_LIG = re.compile(
    r"3\. ?lig|\bliga 3\b|\b3rd\b|\bthird\b|\b2nd liga\b|\b[23]\. lig\b|"
    r"england - (league 1|league 2|national league)|scotland - league (one|two)|"
    r"isthmian|northern premier|southern premier|southern league|regionalliga|oberliga|"
    r"serie [cd]\b|primera federaci|segunda federaci|tercera|primera rfef|segunda b\b|"
    r"tweede divisie|derde divisie|primera b metropolitana|primera c\b|\bj3\b|"
    r"japan - football league|france - national|championnat national|"
    r"division [2-9]\b|[2-9]\. division\b|\bdivision (two|three)\b",
    re.I)


def alt_lig(turnuva: str) -> bool:
    """Turnuva 3. lig ya da daha alt seviyedeyse True."""
    return bool(_ALT_LIG.search(turnuva or ""))

"""OddsPapi istemcisi: yalnızca standart kütüphane kullanır."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TABAN = "https://api.oddspapi.io/v4"
KOK = Path(__file__).resolve().parent.parent
VERI = KOK / "data"


class ApiHatasi(Exception):
    pass


def anahtar_bul() -> str:
    """Anahtarı önce ortam değişkeninden, yoksa proje kökündeki .env dosyasından okur."""
    deger = os.environ.get("ODDSPAPI_KEY")
    if deger:
        return deger.strip()
    env = KOK / ".env"
    if env.exists():
        for satir in env.read_text(encoding="utf-8").splitlines():
            if satir.strip().startswith("ODDSPAPI_KEY="):
                return satir.split("=", 1)[1].strip().strip('"').strip("'")
    raise ApiHatasi(
        "ODDSPAPI_KEY bulunamadı. Proje kökündeki .env dosyasına "
        "ODDSPAPI_KEY=anahtarınız satırını ekleyin."
    )


class OddsPapi:
    def __init__(self, anahtar: str | None = None):
        self.anahtar = anahtar or anahtar_bul()
        self.istek_sayisi = 0

    def _get(self, yol: str, **param) -> object:
        param["apiKey"] = self.anahtar
        url = f"{TABAN}/{yol}?{urllib.parse.urlencode(param)}"
        for deneme in range(4):
            try:
                self.istek_sayisi += 1
                with urllib.request.urlopen(url, timeout=60) as yanit:
                    return json.loads(yanit.read().decode("utf-8"))
            except urllib.error.HTTPError as h:
                govde = h.read().decode("utf-8", "replace")[:300]
                if h.code == 429 and deneme < 3:
                    time.sleep(3 * (deneme + 1))
                    continue
                if h.code == 404:
                    return []  # OddsPapi oranı olmayan istekte 404 döndürür
                raise ApiHatasi(f"{yol}: HTTP {h.code} {govde}") from None
        raise ApiHatasi(f"{yol}: çok fazla istek (429)")

    def kota(self) -> tuple[int, int] | None:
        """(kullanılan, limit). Hesap bilgisi isteği kotadan düşmez."""
        try:
            d = self._get("account")
            self.istek_sayisi -= 1
            a = next(x for x in d["subscriptions"] if x.get("is_active"))
            return a["request_count"], a["request_limit"]
        except Exception:
            return None

    def maclar(self, baslangic: str, bitis: str, spor_id: int = 10) -> list[dict]:
        return self._get("fixtures", sportId=spor_id, **{"from": baslangic, "to": bitis}, hasOdds="true")

    def pazarlar(self, spor_id: int = 10) -> list[dict]:
        """Pazar tanımları nadiren değişir; data/ altında önbelleğe alınır."""
        onbellek = VERI / f"oddspapi_pazarlar_{spor_id}.json"
        if onbellek.exists() and time.time() - onbellek.stat().st_mtime < 7 * 86400:
            return json.loads(onbellek.read_text(encoding="utf-8"))
        veri = self._get("markets", sportId=spor_id)
        VERI.mkdir(exist_ok=True)
        onbellek.write_text(json.dumps(veri), encoding="utf-8")
        return veri

    def turnuva_oranlari(self, bahisci: str, turnuva_idleri: list[int]) -> list[dict]:
        """Bir bahisçinin oranlarını en fazla 5'li turnuva gruplarıyla çeker."""
        sonuc: list[dict] = []
        for i in range(0, len(turnuva_idleri), 5):
            grup = ",".join(str(t) for t in turnuva_idleri[i : i + 5])
            veri = self._get("odds-by-tournaments", bookmaker=bahisci, tournamentIds=grup)
            if isinstance(veri, list):
                sonuc.extend(veri)
            time.sleep(1)
        return sonuc

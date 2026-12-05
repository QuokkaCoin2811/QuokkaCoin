"""pinnapi.com istemcisi: Pinnacle maç öncesi futbol oranları.

Tek istekle tüm maç öncesi futbol maçları ve bütün gol çizgileri gelir
(ücretsiz plan: günde 100 istek). Anahtar .env içindeki PINNAPI_KEY'den okunur.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from .analiz import Pazar
from .api import KOK, ApiHatasi

TABAN = "https://pinnapi.com"
FUTBOL = 1


def anahtar_bul() -> str | None:
    deger = os.environ.get("PINNAPI_KEY")
    if deger:
        return deger.strip()
    env = KOK / ".env"
    if env.exists():
        for satir in env.read_text(encoding="utf-8").splitlines():
            if satir.strip().startswith("PINNAPI_KEY="):
                return satir.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


class Pinnapi:
    def __init__(self, anahtar: str | None = None):
        self.anahtar = anahtar or anahtar_bul()
        if not self.anahtar:
            raise ApiHatasi("PINNAPI_KEY bulunamadı (.env).")
        self.istek_sayisi = 0

    def _get(self, yol: str) -> dict:
        istek = urllib.request.Request(f"{TABAN}{yol}", headers={
            "x-portal-apikey": self.anahtar, "User-Agent": "QuokkaCoin-oranlar/1.0", "Accept": "application/json"})
        self.istek_sayisi += 1
        try:
            with urllib.request.urlopen(istek, timeout=90) as yanit:
                return json.loads(yanit.read().decode("utf-8"))
        except urllib.error.HTTPError as h:
            raise ApiHatasi(f"pinnapi {yol}: HTTP {h.code} {h.read().decode('utf-8', 'replace')[:200]}") from None

    def maclar(self) -> list[dict]:
        """Maç öncesi futbol maçları; OddsPapi maç sözlüğü biçimine çevrilmiş olarak.

        Her öğe: fixtureId, participant1Name, participant2Name, startTime, tournamentName, _kayit
        (_kayit: oranlari_cikar biçiminde {Pazar: {"oranlar": {...}}}).
        """
        veri = self._get(f"/kit/v1/prematch/fixtures?sport_id={FUTBOL}")
        if veri.get("stale"):
            print("Uyarı: pinnapi maç öncesi verisi eski (stale) olarak işaretli.")
        sonuc = []
        for e in veri.get("events", []):
            if e.get("parent_id") or e.get("special") or not e.get("is_have_odds"):
                continue
            kayit = _kayit(e.get("periods", {}).get("num_0") or {})
            if not kayit:
                continue
            ev, dep = _ek(e["home"], e.get("league_name", "")), _ek(e["away"], e.get("league_name", ""))
            sonuc.append({
                "fixtureId": f"pn{e['event_id']}",
                "participant1Name": ev, "participant2Name": dep,
                "startTime": e["starts"], "tournamentName": e.get("league_name", ""),
                "statusId": 0, "_kayit": kayit,
            })
        return sonuc


def _ek(takim: str, lig: str) -> str:
    """Lig adındaki kadın / yaş grubu bilgisini takım adına ekler (iddaa'da "(K)", "U19" diye yazılır);
    böylece eşleştirme A takımıyla karıştırmaz."""
    yas = re.search(r"\bU ?(\d{2})\b", lig)
    if yas and not re.search(r"\bU ?\d{2}\b", takim):
        takim = f"{takim} U{yas.group(1)}"
    if re.search(r"\bwomen\b", lig, re.I) and not re.search(r"\b(women|w)\b", takim, re.I):
        takim = f"{takim} Women"
    return takim


def _kayit(donem: dict) -> dict:
    """pinnapi tam maç dönemini oranlari_cikar çıktısı biçimine çevirir (MS ve A/Ü)."""
    cikti = {}
    ms = donem.get("money_line") or {}
    if all(ms.get(k) for k in ("home", "draw", "away")):
        cikti[Pazar("MS", 0.0)] = {"oranlar": {"1": ms["home"], "X": ms["draw"], "2": ms["away"]}, "ana": True}
    for t in (donem.get("totals") or {}).values():
        if t.get("over") and t.get("under"):
            cikti[Pazar("A/Ü", float(t["points"]))] = {"oranlar": {"Over": t["over"], "Under": t["under"]}, "ana": False}
    return cikti

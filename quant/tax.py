"""Yatırım fonu stopajı (gerçek kişi, Türk lirası fon).

Oran, payın *alış (iktisap) tarihine* göre belirlenir: 30.04.2024'e kadar alınmış bir para piyasası fonu payı
bugün satılsa da stopajı %0'dır. Aynı fondan farklı tarihlerde alınan paylar ilk giren ilk çıkar (FIFO) sırasıyla
satılır. Kaynak: GVK geçici 67. madde kapsamındaki Cumhurbaşkanı kararları; fon izahnameleri ve ürün sayfaları
(ör. TEB Portföy Burgan Bank Para Piyasası Fonu), Habertürk 25.11.2025.

Fonun türü bugünkü FVT stopajından çıkarılır:
  * %0                -> hisse senedi yoğun fon: her dönem %0
  * ~%17,5 ya da yok  -> genel takvim (PPF, borçlanma, katılım, altın, değişken, yabancı hisse ...)
  * başka bir oran    -> o oran, tarih fark etmeksizin (ör. döviz cinsinden fonlar)
"""
from __future__ import annotations

import bisect

import numpy as np
import pandas as pd

# (bu tarihten itibaren alınan paylar, oran)
GENERAL_SCHEDULE = (
    ("2020-12-23", 0.0),
    ("2024-05-01", 0.075),
    ("2024-11-01", 0.10),
    ("2025-02-01", 0.15),
    ("2025-07-09", 0.175),
)
BEFORE_SCHEDULE = 0.10      # 23.12.2020 öncesi alış (veri penceresinin dışında kalır)
CURRENT_GENERAL = GENERAL_SCHEDULE[-1][1]

_STARTS = [pd.Timestamp(d) for d, _ in GENERAL_SCHEDULE]
_RATES = [r for _, r in GENERAL_SCHEDULE]


def general_rate(when) -> float:
    """Genel takvimde `when` tarihinde alınan payın stopaj oranı."""
    i = bisect.bisect_right(_STARTS, pd.Timestamp(when)) - 1
    return BEFORE_SCHEDULE if i < 0 else _RATES[i]


def fund_kind(current_pct) -> float | None:
    """None = genel takvim; sayı = tarihten bağımsız sabit oran (0 dahil)."""
    if current_pct is None or (isinstance(current_pct, float) and np.isnan(current_pct)):
        return None
    x = float(current_pct)
    if x <= 0.01:
        return 0.0
    if abs(x - CURRENT_GENERAL * 100) < 0.6:
        return None
    return min(x, 100.0) / 100


def rate(current_pct, when) -> float:
    """Fonun (bugünkü FVT stopajı current_pct) `when` tarihinde alınan payının stopaj oranı."""
    k = fund_kind(current_pct)
    return general_rate(when) if k is None else k


def rates_at(current: pd.Series, when) -> pd.Series:
    """Her fon için `when` tarihinde alınan payın oranı (current: bugünkü FVT stopajı, %)."""
    g = general_rate(when)
    return current.map(lambda s: g if fund_kind(s) is None else fund_kind(s)).astype(float)


def schedule_text() -> str:
    """Kurallarda gösterilecek kısa takvim: "… 30.04.2024'e kadar %0, … 09.07.2025'ten itibaren %17,5"."""
    parts = []
    for k, (d, r) in enumerate(GENERAL_SCHEDULE):
        start = pd.Timestamp(d)
        end = _STARTS[k + 1] - pd.Timedelta(days=1) if k + 1 < len(_STARTS) else None
        pct = f"%{r * 100:.1f}".replace(".0", "").replace(".", ",")
        span = (f"{start:%d.%m.%Y}–{end:%d.%m.%Y}" if end is not None else f"{start:%d.%m.%Y} sonrası")
        parts.append(f"{span} {pct}")
    return "; ".join(parts)


class Lots:
    """Bir fonun alış lotları (FIFO): [adet, maliyet, alış tarihi]."""

    __slots__ = ("lots", "kind")

    def __init__(self, current_pct):
        self.lots: list[list] = []
        self.kind = fund_kind(current_pct)

    def _rate(self, when) -> float:
        return general_rate(when) if self.kind is None else self.kind

    @property
    def units(self) -> float:
        return sum(u for u, _, _ in self.lots)

    def buy(self, units: float, cost: float, when) -> None:
        if units > 0:
            self.lots.append([units, cost, when])

    def tax_if_sold(self, price: float) -> float:
        """Hepsi bugün satılsa ödenecek stopaj."""
        return sum(self._rate(d) * max(u * price - c, 0.0) for u, c, d in self.lots)

    def sell(self, units: float, price: float) -> tuple[float, float]:
        """FIFO ile `units` adet satar; (brüt tutar, stopaj) döndürür."""
        gross = tax = 0.0
        left = units
        while left > 1e-12 and self.lots:
            u, c, d = self.lots[0]
            take = min(u, left)
            basis = c * take / u
            proceeds = take * price
            tax += self._rate(d) * max(proceeds - basis, 0.0)
            gross += proceeds
            if take >= u - 1e-12:
                self.lots.pop(0)
            else:
                self.lots[0] = [u - take, c - basis, d]
            left -= take
        return gross, tax

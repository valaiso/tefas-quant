"""Yayımlanmış sepetler: kural değişikliği tek başına satış çıkarmasın diye modelin devam ettiği nokta.

Model geçmişi her çalışmada baştan kurulur; seçim kuralları değişince geçmiş sepetler de bugünkü sepet de değişir.
12 Aralık 2026'da kurallar değişti (köklü sınırı her ay uygulanır, eldeki fon göreli uyarıyla satılmaz, Atak'ta enflasyon
şartı 3 dönemin 2'si). Sitede o gün yayında olan 30 Kasım 2026 sepetleri burada sabitlenir: kurulum bu aya gelince
sepet buradan okunur, sonraki kurulumlar yeni kurallarla bu sepetten devam eder. Daha eski aylar yeni kuralla hesaplanan
geriye dönük testtir.

since: fonun sepete kesintisiz girdiği kurulum günü (vergi duyarlı geçişte alış tarihi ve stopaj oranı için).
"""
from __future__ import annotations

import pandas as pd

# Sitede gösterilen değişiklik notu (model sayfası): kuralların değiştiği ay ve aynen korunan son sepet günü
CHANGE = {"label": "Aralık 2026'da", "from": "2026-11-30"}

# {kurulum günü: {profil: [(fon, ağırlık %, ilk kurulum günü, dilim, nakit ayağı mı), ...]}}
PUBLISHED = {
    "2026-11-30": {
        "guvenli": [("BGP", 60, "2024-07-31", None, False), ("IRY", 40, "2026-11-30", None, False)],
        "dengeli": [("BGP", 54, "2024-07-31", "ppf", True), ("AFA", 18, "2026-04-30", "yabancı", False),
                    ("OJK", 18, "2025-01-31", "altın", False), ("PPN", 10, "2026-10-30", "ppf", True)],
        "atak": [("OJK", 35, "2026-01-30", None, False), ("MET", 35, "2026-01-30", None, False),
                 ("YZC", 30, "2026-09-30", None, False)],
    },
}


def published(day, key: str) -> list[tuple] | None:
    """`day` kurulumunda yayımlanmış sepet (varsa). Ay üzerinden eşleşir: ayın son işlem günü tek olduğu için yeterlidir."""
    month = pd.Timestamp(day).to_period("M")
    for d, baskets in PUBLISHED.items():
        if pd.Timestamp(d).to_period("M") == month:
            return baskets.get(key)
    return None

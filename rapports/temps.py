"""Conversions d'heures et de dates utilisées par tous les traitements."""
from __future__ import annotations

import datetime as dt
import math
import re

import pandas as pd

JOURS_FR = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
JOURS_COURTS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]


def vide(v) -> bool:
    """Vrai pour les cellules vides ou les tirets que Hik-Connect met à la place."""
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    if v is pd.NaT:
        return True
    s = str(v).strip()
    return s in ("", "-", "--", "nan", "NaT", "None") or s.lower() in ("n/a", "na")


def en_minutes(v) -> int | None:
    """Heure -> minutes depuis minuit (08:30 -> 510). None si vide."""
    if vide(v):
        return None
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.timedelta):
        return int(v.total_seconds() // 60) % 1440
    if isinstance(v, (int, float)):
        f = float(v) % 1
        return int(round(f * 1440)) % 1440
    m = re.search(r"(\d{1,2}):(\d{2})", str(v))
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def hhmm(m) -> str:
    """Minutes -> 'HH:MM' (gère les valeurs au-delà de minuit)."""
    if m is None or (isinstance(m, float) and math.isnan(m)):
        return ""
    m = int(round(m)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def duree(m) -> str:
    """Minutes -> 'H:MM' sans repli à minuit (pour les cumuls d'heures)."""
    if m is None or (isinstance(m, float) and math.isnan(m)):
        return ""
    m = int(round(m))
    return f"{m // 60}:{m % 60:02d}"


def en_date(v) -> dt.date | None:
    if vide(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)):
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))).date()
    s = str(v).strip()
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def date_fr(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def jours_texte(jours: list[int]) -> str:
    """[0,1,2,3,4] -> 'Lun-Ven'."""
    t = tuple(sorted(jours))
    if t == (0, 1, 2, 3, 4):
        return "Lun-Ven"
    if t == (0, 1, 2, 3, 4, 5):
        return "Lun-Sam"
    if t == tuple(range(7)):
        return "7j/7"
    return ", ".join(JOURS_COURTS[i] for i in t)


def jours_depuis_texte(s) -> list[int]:
    """'Lun-Ven', 'Lun-Sam', '7j/7' ou 'Lun, Mar, Jeu' -> liste de jours (0 = lundi)."""
    if vide(s):
        return [0, 1, 2, 3, 4]
    t = str(s).strip().lower()
    if "7j" in t or "tous" in t:
        return list(range(7))
    noms = [j.lower() for j in JOURS_COURTS]
    m = re.match(r"^\s*(\w{3})\w*\s*-\s*(\w{3})\w*\s*$", t)
    if m and m.group(1)[:3] in noms and m.group(2)[:3] in noms:
        a, b = noms.index(m.group(1)[:3]), noms.index(m.group(2)[:3])
        return list(range(a, b + 1)) if a <= b else list(range(a, 7)) + list(range(0, b + 1))
    res = []
    for part in re.split(r"[,;/ ]+", t):
        if part[:3] in noms:
            res.append(noms.index(part[:3]))
    return sorted(set(res)) or [0, 1, 2, 3, 4]

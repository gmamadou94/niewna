"""Calculs mis en cache, anomalies avec suggestions, périodes et exports Excel."""
from __future__ import annotations

import calendar
import datetime as dt
import tempfile
from collections import OrderedDict
from pathlib import Path

import pandas as pd

from rapports import excel, presence
from rapports.temps import date_fr, en_minutes, hhmm

from . import base

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
GROUPE = {"À l'heure": "ok", "Retard": "ret", "Départ anticipé": "ret", "Retard + départ anticipé": "ret",
          "Entrée manquante": "inc", "Sortie manquante": "inc", "Absent": "abs", "Absence justifiée": "conge", "Congé": "conge", "Férié": "ferie",
          "Hors planning": "hors"}
_cache: OrderedDict = OrderedDict()


# ---------------------------------------------------------------------- périodes
def libelle_mois(d: dt.date) -> str:
    return f"{MOIS[d.month - 1]} {d.year}"


def periode(cle: str | None, org: int) -> tuple[dt.date, dt.date, str, str]:
    """'2026-11' (mois) ou '2026-11-01_2026-11-15' -> (début, fin, clé, libellé)."""
    try:
        if cle and "_" in cle:
            a, b = cle.split("_")
            d, f = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
            if f < d:
                d, f = f, d
            return d, f, f"{d:%Y-%m-%d}_{f:%Y-%m-%d}", f"du {date_fr(d)} au {date_fr(f)}"
        if cle:
            y, m = map(int, cle.split("-")[:2])
            d = dt.date(y, m, 1)
            return d, d.replace(day=calendar.monthrange(y, m)[1]), f"{y}-{m:02d}", libelle_mois(d)
    except (ValueError, TypeError):
        pass
    _, dernier = base.bornes(org)
    ref = dernier or dt.date.today()
    return periode(f"{ref.year}-{ref.month:02d}", org)


def mois_disponibles(org: int) -> list[tuple[str, str]]:
    a, b = base.bornes(org)
    b = b or dt.date.today()
    a = a or b
    res, d = [], dt.date(b.year, b.month, 1)
    while d >= dt.date(a.year, a.month, 1) and len(res) < 36:
        res.append((f"{d.year}-{d.month:02d}", libelle_mois(d).capitalize()))
        d = (d - dt.timedelta(days=1)).replace(day=1)
    return res


# ------------------------------------------------------------------------ calcul
def calcul(org: int, debut: dt.date, fin: dt.date):
    """(détail, synthèse, alertes) avec mise en cache tant que les données de l'organisation ne changent pas."""
    k = (org, debut, fin, base.version(org))
    if k in _cache:
        _cache.move_to_end(k)
        return _cache[k]
    pr = base.projet(org)
    res = presence.calculer(base.pointages(org, debut, fin), base.agents(org), pr, base.regles(org), debut, fin,
                        base.validations(org), feries=base.dates_feriees(org), conges=base.jours_conges(org))
    _cache[k] = res
    while len(_cache) > 16:
        _cache.popitem(last=False)
    return res


def vider_cache() -> None:
    _cache.clear()


# --------------------------------------------------------------------- anomalies
def habitudes(d: pd.DataFrame) -> dict:
    """ID -> (entrée médiane, sortie médiane, nombre de jours complets)."""
    if d.empty:
        return {}
    x = d[d.Statut.isin(presence.PRESENT)]
    e = x["Entrée"].map(en_minutes)
    s = x["Sortie"].map(en_minutes)
    g = pd.DataFrame({"ID": x.ID, "e": e, "s": s}).dropna().groupby("ID")
    return {i: (int(r.e), int(r.s), int(n)) for (i, r), n in zip(g.median().iterrows(), g.size())}


def anomalies(d: pd.DataFrame, projet) -> pd.DataFrame:
    """Journées incomplètes avec une suggestion (habitude de l'agent) et l'heure proposée pour une saisie."""
    if d.empty:
        return pd.DataFrame()
    inc = d[d.Statut.isin(presence.INCOMPLET)].copy()
    if inc.empty:
        return inc
    hab = habitudes(d)
    tol = projet.tolerance_min
    sugg, reco, heure = [], [], []
    for r in inc.itertuples():
        h = hab.get(r.ID)
        prevu = str(r.Prévu)
        debut = en_minutes(prevu[:5]) if prevu else None
        finp = en_minutes(prevu[6:11]) if len(prevu) >= 11 else None
        if r.Statut == "Sortie manquante":
            e = en_minutes(r.Entrée)
            if h and h[2] >= 3:
                sugg.append(f"Sort d'habitude vers {hhmm(h[1])} ({h[2]} jours complets)")
                heure.append(hhmm(h[1]))
            else:
                sugg.append("Pas assez d'historique : vérifier avec le chef de site")
                heure.append(hhmm(finp) if finp is not None else "")
            ok = h and h[2] >= 3 and e is not None and (debut is None or e - debut <= max(60, tol * 4))
            reco.append("Valider" if ok else "Vérifier")
        else:
            s = en_minutes(r.Sortie)
            if h and h[2] >= 3:
                sugg.append(f"Arrive d'habitude vers {hhmm(h[0])} ({h[2]} jours complets)")
                heure.append(hhmm(h[0]))
            else:
                sugg.append("Pas assez d'historique : vérifier avec le chef de site")
                heure.append(hhmm(debut) if debut is not None else "")
            ok = h and h[2] >= 3 and s is not None and (finp is None or (finp - s) % 1440 <= 30 or s >= finp)
            reco.append("Valider" if ok else "Vérifier")
    inc["Suggestion"] = sugg
    inc["Recommandation"] = reco
    inc["Heure proposée"] = heure
    inc["Clé"] = inc.ID + "|" + inc._date.map(lambda x: x.isoformat())
    return inc


# ------------------------------------------------------------------------ export
def excel_bytes(feuilles: list[tuple[str, pd.DataFrame, str]], titre: str) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        chemin = Path(t) / "export.xlsx"
        excel.exporter(str(chemin), [(n, df.drop(columns=[c for c in df.columns if str(c).startswith("_")]) if df is not None else None, note)
                                     for n, df, note in feuilles], titre)
        return chemin.read_bytes()

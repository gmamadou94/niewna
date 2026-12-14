"""Indicateurs RH : absentéisme, indice de Bradford, évolution mensuelle, classement des départements, heures au-delà du shift."""
from __future__ import annotations

import calendar
import datetime as dt

import pandas as pd

from rapports import presence

from . import base, calculs

# seuils usuels de l'indice de Bradford (sur 12 mois glissants ; à lire avec prudence sur une période plus courte)
SEUILS_BRADFORD = [(0, "Normal"), (51, "À surveiller"), (125, "Entretien conseillé"), (400, "Action nécessaire")]
PRESENTS = presence.PRESENT | presence.INCOMPLET


def niveau_bradford(v: float) -> str:
    lib = SEUILS_BRADFORD[0][1]
    for seuil, nom in SEUILS_BRADFORD:
        if v >= seuil:
            lib = nom
    return lib


def mois_precedents(fin_ref: dt.date, n: int) -> list[tuple[dt.date, dt.date]]:
    """Les n mois se terminant par celui de fin_ref (du plus ancien au plus récent)."""
    res, d = [], dt.date(fin_ref.year, fin_ref.month, 1)
    for _ in range(n):
        res.append((d, d.replace(day=calendar.monthrange(d.year, d.month)[1])))
        d = (d - dt.timedelta(days=1)).replace(day=1)
    return res[::-1]


def detail_periode(org: int, mois: list[tuple[dt.date, dt.date]]) -> pd.DataFrame:
    morceaux = []
    a, b = base.bornes(org)
    for d0, d1 in mois:
        if a and b and (d1 < a or d0 > b):
            continue
        d, _, _ = calculs.calcul(org, d0, d1)
        if not d.empty:
            morceaux.append(d.assign(_mois=f"{d0:%Y-%m}"))
    return pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame()


def _supp(d: pd.DataFrame, seuil: int) -> pd.Series:
    """Minutes travaillées au-delà de la durée du shift (jours planifiés présents), selon le shift prévu."""
    trav = d._trav.fillna(0).astype(float)
    s = (trav - d._dshift.astype(float)).clip(lower=0)
    s = s.where(s >= seuil, 0)
    return s.where(d.Statut.isin(presence.PRESENT), 0)


def par_agent(d: pd.DataFrame, seuil_hs: int, tol: int) -> pd.DataFrame:
    if d.empty:
        return pd.DataFrame()
    plan = d[d.Statut != "Hors planning"].sort_values(["ID", "_date"])
    rows = []
    for ident, x in plan.groupby("ID", sort=False):
        absent = (x.Statut == "Absent").astype(int).tolist()
        episodes = sum(1 for i, v in enumerate(absent) if v and (i == 0 or not absent[i - 1]))
        jours_abs = sum(absent)
        dus = int((~x.Statut.isin(["Absence justifiée", "Férié"])).sum())
        presents = int(x.Statut.isin(PRESENTS).sum())
        a_lheure = int((x.Statut == "À l'heure").sum())
        complets = int(x.Statut.isin(presence.PRESENT).sum())
        rows.append({
            "Nom": x.Nom.iloc[0], "ID": ident, "Service": x.Service.iloc[0] or "(Sans service)",
            "Jours dus": dus, "Jours présents": presents, "Jours d'absence": jours_abs, "Épisodes d'absence": episodes,
            "Taux d'absentéisme %": round(100 * jours_abs / dus, 1) if dus else 0.0,
            "Indice de Bradford": episodes * episodes * jours_abs,
            "Retards": int((x._retard.fillna(0) > tol).sum()),
            "Ponctualité %": round(100 * a_lheure / complets) if complets else 0,
            "Absences justifiées (jours)": int((x.Statut == "Absence justifiée").sum()),
        })
    t = pd.DataFrame(rows)
    hs = d.assign(_s=_supp(d, seuil_hs)).groupby("ID")._s.sum()
    t["Heures au-delà du shift"] = t.ID.map(hs).fillna(0).div(60).round(1)
    t["Niveau Bradford"] = t["Indice de Bradford"].map(niveau_bradford)
    return t


def par_departement(t: pd.DataFrame) -> pd.DataFrame:
    if t.empty:
        return t
    g = t.groupby("Service").agg(**{
        "Agents": ("ID", "count"), "Jours dus": ("Jours dus", "sum"), "Jours d'absence": ("Jours d'absence", "sum"),
        "Retards": ("Retards", "sum"), "Bradford moyen": ("Indice de Bradford", "mean"),
        "Agents à surveiller": ("Indice de Bradford", lambda v: int((v >= 51).sum())),
        "Heures au-delà du shift": ("Heures au-delà du shift", "sum"),
        "Jours présents": ("Jours présents", "sum")}).reset_index()
    g["Taux d'absentéisme %"] = (100 * g["Jours d'absence"] / g["Jours dus"].where(g["Jours dus"] > 0)).round(1).fillna(0)
    g["Taux de présence %"] = (100 * g["Jours présents"] / g["Jours dus"].where(g["Jours dus"] > 0)).round(1).fillna(0)
    g["Retards par agent"] = (g.Retards / g.Agents).round(1)
    g["Bradford moyen"] = g["Bradford moyen"].round()
    g = g.sort_values(["Taux d'absentéisme %", "Retards par agent"]).reset_index(drop=True)
    g.insert(0, "Rang", range(1, len(g) + 1))
    return g[["Rang", "Service", "Agents", "Taux de présence %", "Taux d'absentéisme %", "Retards par agent", "Bradford moyen",
              "Agents à surveiller", "Heures au-delà du shift"]]


def evolution(d: pd.DataFrame, seuil_hs: int) -> pd.DataFrame:
    if d.empty:
        return d
    rows = []
    for mois, x in d.groupby("_mois"):
        plan = x[x.Statut != "Hors planning"]
        dus = int((~plan.Statut.isin(["Absence justifiée", "Férié"])).sum())
        presents = int(plan.Statut.isin(PRESENTS).sum())
        complets = plan[plan.Statut.isin(presence.PRESENT)]
        rows.append({"Mois": mois, "Agents": x.ID.nunique(),
                     "Taux de présence %": round(100 * presents / dus, 1) if dus else 0,
                     "Taux d'absentéisme %": round(100 * (plan.Statut == "Absent").sum() / dus, 1) if dus else 0,
                     "Ponctualité %": round(100 * (complets.Statut == "À l'heure").sum() / len(complets), 1) if len(complets) else 0,
                     "Retards": int(complets.Statut.isin(["Retard", "Retard + départ anticipé"]).sum()),
                     "Journées incomplètes": int(plan.Statut.isin(presence.INCOMPLET).sum()),
                     "Heures au-delà du shift": round(_supp(x, seuil_hs).sum() / 60)})
    return pd.DataFrame(rows)


def calculer(org: int, fin_ref: dt.date, nb_mois: int) -> dict:
    mois = mois_precedents(fin_ref, nb_mois)
    d = detail_periode(org, mois)
    r = base.regles(org)
    tol = base.projet(org).tolerance_min
    t = par_agent(d, r.seuil_hs_min, tol)
    return {"mois": mois, "agents": t, "departements": par_departement(t), "evolution": evolution(d, r.seuil_hs_min)}

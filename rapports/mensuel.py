"""Synthèse mensuelle par agent à partir des journées classées (rapport par shift)."""
from __future__ import annotations

import pandas as pd

from .temps import duree


def par_agent(classe: pd.DataFrame, tolerance: int) -> pd.DataFrame:
    if classe.empty:
        return pd.DataFrame()
    rows = []
    for ident, x in classe.groupby("ID", sort=False):
        st = x.Statut
        pres = int((st != "Absent").sum())
        ok = int((st == "À l'heure").sum())
        retards = x[x._retard > tolerance]
        rows.append({
            "Nom": x.Nom.iloc[0], "ID": ident, "Service": x.Service.iloc[0],
            "Horaire(s)": ", ".join(sorted(set(x.Horaire))),
            "Jours planifiés": len(x), "Jours présents": pres, "À l'heure": ok,
            "Retards": len(retards), "Cumul retards": duree(retards._retard.sum()) if len(retards) else "",
            "Départs anticipés": int((x._avance > tolerance).sum()),
            "Pointages incomplets": int(st.isin(["Entrée manquante", "Sortie manquante"]).sum()),
            "Absences": int((st == "Absent").sum()),
            "Heures travaillées": duree(x._trav.dropna().sum()) if x._trav.notna().any() else "",
            "Taux de présence %": round(100 * pres / len(x)) if len(x) else 0,
            "Ponctualité %": round(100 * ok / pres) if pres else 0,
        })
    out = pd.DataFrame(rows)
    cle = out.Service.eq("").astype(int).astype(str) + out.Service + "|" + out.Nom.eq("(Sans nom)").astype(int).astype(str) + out.Nom
    return out.loc[cle.sort_values().index].reset_index(drop=True)


def par_service(agents: pd.DataFrame) -> pd.DataFrame:
    if agents.empty:
        return pd.DataFrame()
    g = agents.groupby("Service").agg(**{
        "Agents": ("ID", "count"), "Jours planifiés": ("Jours planifiés", "sum"), "Jours présents": ("Jours présents", "sum"),
        "À l'heure": ("À l'heure", "sum"), "Retards": ("Retards", "sum"), "Départs anticipés": ("Départs anticipés", "sum"),
        "Pointages incomplets": ("Pointages incomplets", "sum"), "Absences": ("Absences", "sum")}).reset_index()
    g["Taux de présence %"] = (100 * g["Jours présents"] / g["Jours planifiés"].where(g["Jours planifiés"] > 0)).round().fillna(0).astype(int)
    g["Ponctualité %"] = (100 * g["À l'heure"] / g["Jours présents"].where(g["Jours présents"] > 0)).round().fillna(0).astype(int)
    return g

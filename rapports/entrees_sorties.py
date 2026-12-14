"""Entrées / sorties lisibles à partir des pointages bruts (Access Record Retrieval)."""
from __future__ import annotations

import pandas as pd

from .projet import Projet
from .temps import JOURS_FR, date_fr, duree, en_minutes, hhmm


def journalier(pointages: pd.DataFrame, projet: Projet, fusion: bool = True) -> pd.DataFrame:
    """Une ligne par agent et par jour : entrée = 1er pointage, sortie = dernier.

    - la sortie n'est retenue que si elle est au moins `ecart_sortie_min` après l'entrée ;
    - un pointage unique après `heure_bascule` est compté comme une sortie.
    fusion=False : une ligne par terminal (les lecteurs sont traités séparément).
    """
    if pointages.empty:
        return pd.DataFrame()
    p = pointages.copy()
    p["Date"] = p.Horodatage.dt.date
    cles = ["ID", "Date"] if fusion else ["ID", "Terminal", "Date"]
    g = p.groupby(cles).agg(Nom=("Nom", "first"), Service=("Service", "first"),
                            premier=("Horodatage", "min"), dernier=("Horodatage", "max"), Pointages=("Horodatage", "size"),
                            Terminaux=("Terminal", lambda s: ", ".join(sorted(set(s))))).reset_index()
    if "Sens" in p.columns and (p.Sens != "").any():
        # appareils qui distinguent entrée et sortie : 1re entrée et dernière sortie du jour
        e_ = p[p.Sens == "Entrée"].groupby(cles).Horodatage.min().rename("e_")
        s_ = p[p.Sens == "Sortie"].groupby(cles).Horodatage.max().rename("s_")
        g = g.merge(e_, left_on=cles, right_index=True, how="left").merge(s_, left_on=cles, right_index=True, how="left")
        g["premier"] = g.e_.fillna(g.premier)
        g["dernier"] = g.s_.fillna(g.dernier)
    ecart = (g.dernier - g.premier).dt.total_seconds() / 60 >= projet.ecart_sortie_min
    bascule = en_minutes(projet.heure_bascule) or 780
    apres = (g.premier.dt.hour * 60 + g.premier.dt.minute) >= bascule
    g["EntreeMin"] = (g.premier.dt.hour * 60 + g.premier.dt.minute).where(ecart | ~apres)
    g["SortieMin"] = (g.dernier.dt.hour * 60 + g.dernier.dt.minute).where(ecart | apres)
    g["DureeMin"] = (g.dernier - g.premier).dt.total_seconds().div(60).round().where(ecart)
    g["Statut"] = "OK"
    g.loc[g.EntreeMin.isna(), "Statut"] = "Entrée non pointée"
    g.loc[g.SortieMin.isna(), "Statut"] = "Sortie non pointée"
    g["Nom"] = g.Nom.replace("", "(Sans nom)")
    out = pd.DataFrame({
        "Nom": g.Nom, "ID": g.ID, "Service": g.Service,
        **({} if fusion else {"Terminal": g.Terminal}),
        "Date": g.Date.map(date_fr), "Jour": g.Date.map(lambda d: JOURS_FR[d.weekday()]),
        "Entrée": g.EntreeMin.map(lambda v: hhmm(v) if pd.notna(v) else ""),
        "Sortie": g.SortieMin.map(lambda v: hhmm(v) if pd.notna(v) else ""),
        "Durée": g.DureeMin.map(lambda v: duree(v) if pd.notna(v) else ""),
        "Pointages": g.Pointages, "Terminaux": g.Terminaux, "Statut": g.Statut,
        "_date": g.Date, "_entree": g.EntreeMin, "_sortie": g.SortieMin, "_duree": g.DureeMin,
    })
    sans_nom = out.Nom == "(Sans nom)"
    return pd.concat([out[~sans_nom].sort_values(["Nom", "ID", "_date"]), out[sans_nom].sort_values(["ID", "_date"])], ignore_index=True)


def recapitulatif(jour: pd.DataFrame) -> pd.DataFrame:
    if jour.empty:
        return pd.DataFrame()
    cles = ["ID", "Terminal"] if "Terminal" in jour.columns else ["ID"]
    rows = []
    for k, x in jour.groupby(cles, sort=False):
        ok = x[x.Statut == "OK"]
        ent = x._entree.dropna()
        rows.append({
            "Nom": x.Nom.iloc[0], "ID": x.ID.iloc[0], "Service": x.Service.iloc[0],
            **({"Terminal": x.Terminal.iloc[0]} if "Terminal" in x else {}),
            "Jours pointés": len(x), "Jours complets": len(ok),
            "Entrée non pointée": int((x.Statut == "Entrée non pointée").sum()),
            "Sortie non pointée": int((x.Statut == "Sortie non pointée").sum()),
            "Heures de présence": duree(ok._duree.sum()) if len(ok) else "",
            "Moyenne / jour": duree(ok._duree.mean()) if len(ok) else "",
            "Arrivée moyenne": hhmm(ent.mean()) if len(ent) else "",
            "Arrivée la plus tardive": hhmm(ent.max()) if len(ent) else "",
        })
    return pd.DataFrame(rows)


def grille(jour: pd.DataFrame) -> pd.DataFrame:
    """Tableau agent × jour avec « HH:MM → HH:MM » (?? = pointage manquant)."""
    if jour.empty:
        return pd.DataFrame()
    j = jour.copy()
    j["cell"] = j["Entrée"].replace("", "??") + " → " + j["Sortie"].replace("", "??")
    idx = ["Nom", "ID"] + (["Terminal"] if "Terminal" in j.columns else [])
    dates = sorted(j._date.unique())
    j["col"] = j._date.map(lambda d: f"{['Lu','Ma','Me','Je','Ve','Sa','Di'][d.weekday()]} {d.day:02d}/{d.month:02d}")
    piv = j.pivot_table(index=idx, columns="col", values="cell", aggfunc="first", sort=False)
    cols = [f"{['Lu','Ma','Me','Je','Ve','Sa','Di'][d.weekday()]} {d.day:02d}/{d.month:02d}" for d in dates]
    piv = piv.reindex(columns=cols).fillna("")
    stats = j.groupby(idx, sort=False).agg(**{"Jours présents": ("Statut", "size"), "Jours complets": ("Statut", lambda s: int((s == "OK").sum()))})
    return piv.join(stats).reset_index()


def refus(rejets: pd.DataFrame) -> pd.DataFrame:
    if rejets.empty:
        return pd.DataFrame(columns=["Nom", "ID", "Terminal", "Date", "Heure", "Résultat"])
    r = rejets.sort_values("Horodatage")
    return pd.DataFrame({"Nom": r.Nom.replace("", "(Sans nom)"), "ID": r.ID, "Terminal": r.Terminal,
                         "Date": r.Horodatage.dt.strftime("%d/%m/%Y"), "Heure": r.Horodatage.dt.strftime("%H:%M:%S"), "Résultat": r.Resultat})

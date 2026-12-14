"""Rapport par shift : statut de chaque agent-jour par rapport à son horaire."""
from __future__ import annotations

import pandas as pd

from .projet import Projet
from .temps import date_fr, duree, hhmm

STATUTS = ["À l'heure", "Retard", "Départ anticipé", "Retard + départ anticipé", "Entrée manquante", "Sortie manquante", "Absent"]
GROUPE = {"À l'heure": "A l'heure", "Retard": "Retard", "Départ anticipé": "Départ anticipé", "Retard + départ anticipé": "Retard",
          "Entrée manquante": "Incomplet", "Sortie manquante": "Incomplet", "Absent": "Absent"}


def classer(lignes: pd.DataFrame, projet: Projet) -> pd.DataFrame:
    """Ajoute Prévu, Retard (min), Avance (min), Travaillé (min) et Statut.

    `lignes` : ID, Nom, Service, Date, Horaire, Debut, Fin, Entree, Sortie (minutes).
    Les heures prévues manquantes sont reprises de l'horaire du projet.
    """
    tol = projet.tolerance_min
    res = []
    for r in lignes.itertuples(index=False):
        d, f = r.Debut, r.Fin
        h = projet.horaire(r.Horaire)
        if (d is None or pd.isna(d) or f is None or pd.isna(f)) and h:
            d, f = h.d, h.f
        if d is not None and not pd.isna(d) and f is not None and not pd.isna(f) and f <= d:
            f += 1440
        e, s = r.Entree, r.Sortie
        e = None if e is None or pd.isna(e) else int(e)
        s = None if s is None or pd.isna(s) else int(s)
        if s is not None and d is not None and not pd.isna(d) and f > 1440 and s < d - 180:
            s += 1440  # sortie après minuit pour un shift de nuit
        if e is not None and s is not None and e == s:
            s = None
        retard = avance = trav = None
        if e is None and s is None:
            st = "Absent"
        elif e is None:
            st = "Entrée manquante"
        elif s is None:
            st = "Sortie manquante"
            retard = max(0, e - d) if d is not None and not pd.isna(d) else None
        else:
            trav = s - e if s > e else s + 1440 - e
            retard = max(0, e - d) if d is not None and not pd.isna(d) else None
            avance = max(0, f - s) if f is not None and not pd.isna(f) else None
            L, A = (retard or 0) > tol, (avance or 0) > tol
            st = "Retard + départ anticipé" if L and A else "Retard" if L else "Départ anticipé" if A else "À l'heure"
        res.append(dict(Nom=r.Nom, ID=r.ID, Service=r.Service, Date=r.Date, Horaire=r.Horaire,
                        Prévu=(f"{hhmm(d)}-{hhmm(f)}" if d is not None and not pd.isna(d) else ""),
                        Entrée=hhmm(e) if e is not None else "", Sortie=hhmm(s) if s is not None else "",
                        **{"Retard (min)": retard if retard else None, "Avance départ (min)": avance if avance else None,
                           "Travaillé": duree(trav) if trav else ""},
                        Statut=st, _trav=trav, _retard=retard or 0, _avance=avance or 0))
    out = pd.DataFrame(res)
    for col in ("Retard (min)", "Avance départ (min)"):
        if col in out:
            out[col] = out[col].astype("Int64")
    if not out.empty:
        out = out.sort_values(["Date", "Horaire", "Nom"], key=lambda c: c.astype(str)).reset_index(drop=True)
    return out


def synthese_par_shift(classe: pd.DataFrame, projet: Projet) -> pd.DataFrame:
    if classe.empty:
        return pd.DataFrame()
    rows = []
    for hor, x in classe.groupby("Horaire"):
        st = x.Statut
        pres = int((st != "Absent").sum())
        ok = int((st == "À l'heure").sum())
        h = projet.horaire(hor)
        rows.append({"Shift": hor, "Plage": h.plage if h else (x["Prévu"].iloc[0] if len(x) else ""),
                     "Agents": x.ID.nunique(), "Agents-jours": len(x), "Présents": pres, "À l'heure": ok,
                     "Retards": int(st.isin(["Retard", "Retard + départ anticipé"]).sum()),
                     "Départs anticipés": int(st.isin(["Départ anticipé", "Retard + départ anticipé"]).sum()),
                     "Incomplets": int(st.isin(["Entrée manquante", "Sortie manquante"]).sum()),
                     "Absents": int((st == "Absent").sum()),
                     "Ponctualité %": round(100 * ok / pres) if pres else 0,
                     "Retard moyen (min)": round(x.loc[x._retard > projet.tolerance_min, "_retard"].mean()) if (x._retard > projet.tolerance_min).any() else 0})
    return pd.DataFrame(rows).sort_values("Shift", key=lambda c: c.str.replace(r"(\d+)", lambda m: m.group(1).zfill(3), regex=True)).reset_index(drop=True)


def pour_affichage(classe: pd.DataFrame) -> pd.DataFrame:
    if classe.empty:
        return classe
    out = classe.drop(columns=[c for c in classe.columns if c.startswith("_")]).copy()
    out["Date"] = out["Date"].map(lambda d: date_fr(d) if d else "")
    return out

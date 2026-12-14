"""Import d'une liste d'agents (matricules, taux, horaires) depuis Excel ou CSV."""
from __future__ import annotations

import pandas as pd

from . import lecture
from .lecture import _col, _norm
from .temps import jours_depuis_texte, jours_texte


def lire(chemin: str, existants: pd.DataFrame) -> pd.DataFrame:
    """Fichier Excel/CSV (ID + Nom, Service, Mode, Taux, Horaire, Jours…) -> lignes d'agents à enregistrer."""
    feuilles = lecture._feuilles(chemin)
    for _, df in feuilles.items():
        i = lecture._entete(df, lambda cs: any(x in ("id", "matricule", "person id", "employee id", "no") for x in cs))
        if i < 0:
            continue
        h = [_norm(x) for x in df.iloc[i].tolist()]
        col = dict(id=_col(h, [r"^id$", r"matricule", r"person id", r"employee id", r"^no$"]),
                   nom=_col(h, [r"^nom$", r"^name$", r"nom complet", r"full name"]), service=_col(h, [r"service", r"department", r"departement", r"organization"]),
                   mode=_col(h, [r"^mode", r"^suivi", r"type de paie", r"paiement"]), taux=_col(h, [r"^taux", r"salaire", r"montant", r"rate", r"tarif"]),
                   horaire=_col(h, [r"horaire propose", r"^horaire$", r"horaire", r"shift", r"timetable"], r"plage"),
                   jours=_col(h, [r"jours de travail", r"^jours$", r"days"], r"pointes|analyses|prevus"))
        if col["id"] < 0:
            continue
        connus = existants.set_index("ID").to_dict("index")
        lignes = []
        for _, r in df.iloc[i + 1:].iterrows():
            v = r.tolist()
            ident = lecture._ident(v[col["id"]])
            if not ident:
                continue
            e = dict(connus.get(ident, {"Nom": "", "Service": "", "Mode": "Suivi si pointages", "Taux": 0, "Horaire": "", "Jours": "Lun-Ven", "Actif": True}))
            for k, champ in (("nom", "Nom"), ("service", "Service"), ("horaire", "Horaire"), ("jours", "Jours")):
                if col[k] >= 0 and not pd.isna(v[col[k]]) and str(v[col[k]]).strip():
                    e[champ] = str(v[col[k]]).strip()
            if col["jours"] >= 0 and isinstance(v[col["jours"]], str):
                e["Jours"] = jours_texte(jours_depuis_texte(v[col["jours"]]))
            if col["mode"] >= 0 and isinstance(v[col["mode"]], str):
                t = v[col["mode"]].lower()
                e["Mode"] = "Suivi permanent" if any(k in t for k in ("perm", "jour", "mens", "daily", "month", "oui", "yes")) else "Suivi si pointages"
            if col["taux"] >= 0:
                try:
                    e["Taux"] = float(str(v[col["taux"]]).replace(" ", "").replace(" ", "").replace(",", "."))
                except ValueError:
                    pass
            e["ID"] = ident
            lignes.append(e)
        if lignes:
            return pd.DataFrame(lignes)[["ID", "Nom", "Service", "Mode", "Taux", "Horaire", "Jours", "Actif"]]
    raise ValueError("Colonne ID (ou Matricule) introuvable dans ce fichier.")

"""Lecture des exports Hik-Connect (et d'autres pointeuses au format tableau).

- Access Record Retrieval : un passage par ligne (pointages bruts).
- First In Last Out / Total Time Card : une ligne par agent et par jour, avec l'horaire.
- Fichier d'affectations : ID + horaire + jours de travail (produit par l'onglet Affectations).
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pandas as pd

from .temps import en_date, en_minutes, jours_depuis_texte, vide


class ErreurLecture(Exception):
    pass


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s if s is not None else "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _ident(v) -> str:
    """ID propre : sans apostrophe Excel ('00000005), sans .0 final."""
    return "" if vide(v) else str(v).strip().lstrip("'’").strip().removesuffix(".0")


def type_fichier(chemin: str) -> str:
    """'filo', 'pointages', 'rapport' (rapport déjà produit par l'application) ou 'inconnu'."""
    for _, df in _feuilles(chemin).items():
        if len(df) and "–" in str(df.iloc[0, 0]) and _entete(df, lambda c: "statut" in c or "entree" in c) >= 0:
            return "rapport"
        if _entete(df, lambda c: any(re.search(r"timetable|shift|horaire", x) for x in c) and any(re.search(r"^id$|employee id|person id|matricule", x) for x in c)) >= 0:
            if _entete(df, lambda c: any(re.search(r"first check in|check in|entree", x) for x in c)) >= 0:
                return "filo"
    from . import import_universel as imp
    c = imp.analyser(chemin)
    if c is not None:
        return "pointages"
    return "inconnu"


def _feuilles(chemin: str) -> dict[str, pd.DataFrame]:
    p = Path(chemin)
    if p.suffix.lower() == ".csv":
        for enc in ("utf-8-sig", "latin-1"):
            try:
                return {"csv": pd.read_csv(p, header=None, dtype=object, sep=None, engine="python", encoding=enc)}
            except UnicodeDecodeError:
                continue
    try:
        return pd.read_excel(p, sheet_name=None, header=None, dtype=object)
    except Exception as e:  # fichier ouvert dans Excel, format inconnu...
        raise ErreurLecture(f"Impossible d'ouvrir « {p.name} » : {e}. Fermez-le dans Excel et réessayez.") from e


def _entete(df: pd.DataFrame, test) -> int:
    for i in range(min(40, len(df))):
        cells = [_norm(x) for x in df.iloc[i].tolist()]
        if test(cells):
            return i
    return -1


def _col(entete: list[str], motifs: list[str], exclure: str | None = None) -> int:
    for m in motifs:
        rx = re.compile(m)
        for i, h in enumerate(entete):
            if rx.search(h) and not (exclure and re.search(exclure, h)):
                return i
    return -1


# --------------------------------------------------------------- pointages bruts
def lire_pointages(chemins: list[str], correspondances: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retourne (pointages acceptés, pointages refusés), quel que soit l'appareil.

    Colonnes : ID, Nom, Service, Horodatage, Terminal, Lecteur, Resultat, Sens, Fichier.
    `correspondances` : {chemin: Correspondance} choisies par l'utilisateur (sinon détection automatique).
    """
    from . import import_universel as imp

    ok, ko = [], []
    for chemin in chemins:
        c = (correspondances or {}).get(chemin) or imp.analyser(chemin)
        if c is None or c.confiance < 0.5:
            raise imp.ImportImpossible(chemin, f"« {Path(chemin).name} » : colonnes non reconnues automatiquement. "
                                               "Indiquez la correspondance des colonnes (page Formats d'import).")
        a, r = imp.extraire(chemin, c)
        if a.empty and r.empty:
            raise imp.ImportImpossible(chemin, f"« {Path(chemin).name} » : aucune ligne de pointage lisible avec cette correspondance.")
        ok.append(a)
        ko.append(r)
    cols = ["ID", "Nom", "Service", "Horodatage", "Terminal", "Lecteur", "Resultat", "Sens", "Fichier"]
    a = pd.concat(ok, ignore_index=True)[cols] if ok else pd.DataFrame(columns=cols)
    r = pd.concat(ko, ignore_index=True)[cols] if ko else pd.DataFrame(columns=cols)
    a["Horodatage"] = pd.to_datetime(a.Horodatage)
    r["Horodatage"] = pd.to_datetime(r.Horodatage)
    a = a.drop_duplicates(["ID", "Horodatage", "Terminal"]).sort_values(["ID", "Horodatage"]).reset_index(drop=True)
    noms = a[a.Nom != ""].groupby("ID").Nom.first()
    a["Nom"] = a.ID.map(noms).astype(object).fillna("")
    servs = a[a.Service != ""].groupby("ID").Service.agg(lambda s: s.mode().iloc[0])
    a["Service"] = a.ID.map(servs).astype(object).fillna("")
    return a, r


# --------------------------------------------------------- First In Last Out
def lire_filo(chemin: str) -> pd.DataFrame:
    """Export First In Last Out -> ID, Nom, Service, Date, Horaire, Debut, Fin, Entree, Sortie (minutes)."""
    derniere = None
    for _, df in _feuilles(chemin).items():
        i = _entete(df, lambda c: any(re.search(r"timetable|shift|horaire", x) for x in c) and any(re.search(r"^id$|employee id|person id|matricule", x) for x in c))
        if i < 0:
            derniere = "Colonnes « ID » et « Timetable » introuvables."
            continue
        h = [_norm(x) for x in df.iloc[i].tolist()]
        c = dict(
            prenom=_col(h, [r"^first name$", r"prenom"]), nomfam=_col(h, [r"^last name$"]), nom=_col(h, [r"^name$", r"full name", r"person name"]),
            id=_col(h, [r"^id$", r"employee id", r"person id", r"matricule"]), dep=_col(h, [r"department", r"service", r"organization"]),
            date=_col(h, [r"^date$", r"attendance date"]), hor=_col(h, [r"^timetable$", r"timetable", r"shift", r"horaire"]),
            deb=_col(h, [r"work start", r"start time", r"scheduled start"]), fin=_col(h, [r"work end", r"end time", r"scheduled end"]),
            ent=_col(h, [r"first check in", r"check in time", r"^check in$", r"entree"], r"valid|period"),
            sor=_col(h, [r"last check out", r"check out time", r"^check out$", r"sortie"], r"valid|period"),
        )
        if c["ent"] < 0 or c["sor"] < 0:
            derniere = "Colonnes First Check-In / Last Check-Out introuvables."
            continue
        lignes = []
        for _, r in df.iloc[i + 1:].iterrows():
            v = r.tolist()
            ident = _ident(v[c["id"]])
            if not ident:
                continue
            if c["nom"] >= 0:
                nom = "" if vide(v[c["nom"]]) else str(v[c["nom"]]).strip()
            else:
                nom = " ".join(str(v[k]).strip() for k in (c["prenom"], c["nomfam"]) if k >= 0 and not vide(v[k]))
            lignes.append(dict(
                ID=ident, Nom=nom or "(Sans nom)", Service="" if c["dep"] < 0 or vide(v[c["dep"]]) else str(v[c["dep"]]).strip(),
                Date=en_date(v[c["date"]]) if c["date"] >= 0 else None,
                Horaire="(Sans horaire)" if c["hor"] < 0 or vide(v[c["hor"]]) else str(v[c["hor"]]).strip(),
                Debut=en_minutes(v[c["deb"]]) if c["deb"] >= 0 else None, Fin=en_minutes(v[c["fin"]]) if c["fin"] >= 0 else None,
                Entree=en_minutes(v[c["ent"]]), Sortie=en_minutes(v[c["sor"]]),
            ))
        if not lignes:
            derniere = "Aucune ligne de données sous l'en-tête."
            continue
        return pd.DataFrame(lignes)
    raise ErreurLecture(f"« {Path(chemin).name} » : {derniere or 'format non reconnu'} Utilisez l'export First In Last Out (Daily Report).")


# ----------------------------------------------------------------- affectations
def lire_affectations(chemin: str) -> pd.DataFrame:
    """Fichier ID / Horaire / Jours -> DataFrame (ID, Nom, Horaire, Jours=list[int])."""
    for nom_feuille, df in _feuilles(chemin).items():
        i = _entete(df, lambda c: any(x == "id" for x in c) and any("horaire" in x or "shift" in x or "timetable" in x for x in c))
        if i < 0:
            continue
        h = [_norm(x) for x in df.iloc[i].tolist()]
        c_id = _col(h, [r"^id$"])
        c_h = _col(h, [r"horaire propose", r"^horaire$", r"horaire", r"shift", r"timetable"], r"plage")
        c_j = _col(h, [r"jours de travail", r"^jours$", r"days"], r"pointes|analyses")
        c_n = _col(h, [r"^nom$", r"^name$"])
        c_a = _col(h, [r"^action$"])
        res = []
        for _, r in df.iloc[i + 1:].iterrows():
            v = r.tolist()
            if vide(v[c_id]) or vide(v[c_h]):
                continue
            if c_a >= 0 and not vide(v[c_a]) and "affecter" not in str(v[c_a]).lower():
                continue
            res.append(dict(ID=_ident(v[c_id]), Nom="" if c_n < 0 or vide(v[c_n]) else str(v[c_n]),
                            Horaire=str(v[c_h]).strip(), Jours=jours_depuis_texte(v[c_j] if c_j >= 0 else None)))
        if res:
            return pd.DataFrame(res).drop_duplicates("ID", keep="last")
    raise ErreurLecture(f"« {Path(chemin).name} » : colonnes ID et Horaire introuvables.")

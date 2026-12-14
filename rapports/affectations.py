"""Analyse des pointages pour proposer le meilleur horaire de chaque agent,
et reconstitution des journées à partir d'un fichier d'affectations."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .projet import Horaire, Projet
from .temps import date_fr, jours_texte

CATEGORIES = {
    "B": "B. Horaire fixe identifié",
    "C": "C. Rotation entre deux horaires",
    "D": "D. Horaire le plus proche (retards fréquents)",
    "E": "E. Données insuffisantes",
    "F": "F. Pointages irréguliers",
}


def _base(pointages: pd.DataFrame) -> tuple[pd.Timestamp, list[dt.date]]:
    d0 = pd.Timestamp(pointages.Horodatage.min().date())
    d1 = pointages.Horodatage.max().date()
    jours = [d.date() for d in pd.date_range(d0, d1)]
    return d0, jours


def _score(ts: np.ndarray, bases: np.ndarray, wd: np.ndarray, h: Horaire, projet: Projet):
    """ts : heures depuis D0 triées ; bases : début de chaque jour (heures).

    Retourne (jours conformes, jours partiels, pointages inexpliqués, jours de semaine conformes, écart moyen en heures).
    """
    (ea, eb), (sa, sb) = h.fenetres(projet.fenetre_min)
    S, E, tol = h.d / 60, h.f / 60, projet.tolerance_min / 60
    li, ri = np.searchsorted(ts, bases + ea / 60, "left"), np.searchsorted(ts, bases + eb / 60, "right")
    lo, ro = np.searchsorted(ts, bases + sa / 60, "left"), np.searchsorted(ts, bases + sb / 60, "right")
    has_i, has_o = ri > li, ro > lo
    actif = has_i | has_o
    if not actif.any():
        return 0, 0, len(ts), [], 9.0
    first_i = np.where(has_i, ts[np.minimum(li, len(ts) - 1)] - bases, np.nan)
    last_o = np.where(has_o, ts[np.maximum(ro - 1, 0)] - bases, np.nan)
    ok_i = has_i & (first_i <= S + tol)
    ok_o = has_o & (last_o >= E - tol)
    conf = ok_i & ok_o
    # pointages couverts par une fenêtre
    marque = np.zeros(len(ts) + 1, dtype=int)
    for a, b in ((li, ri), (lo, ro)):
        np.add.at(marque, a[b > a], 1)
        np.add.at(marque, b[b > a], -1)
    couverts = int((np.cumsum(marque)[:-1] > 0).sum())
    dev = np.concatenate([np.abs(first_i[has_i] - S), np.abs(last_o[has_o] - E)])
    return int(conf.sum()), int((actif & ~conf).sum()), len(ts) - couverts, list(wd[conf]), float(dev.mean()) if len(dev) else 9.0


def _jours_normalises(dates: pd.Series) -> list[int]:
    """Jours habituels : lun-ven si l'agent vient au moins 3 jours de semaine, + sam/dim s'il vient 2 fois ou plus."""
    vc = pd.Series([d.weekday() for d in set(dates)]).value_counts()
    sem = sum(1 for i in range(5) if vc.get(i, 0) >= 1)
    jours = [0, 1, 2, 3, 4] if sem >= 3 else [i for i in range(5) if vc.get(i, 0) >= 1]
    if vc.get(5, 0) >= 2:
        jours.append(5)
    if vc.get(6, 0) >= 2:
        jours.append(6)
    return jours


def analyser(pointages: pd.DataFrame, projet: Projet, fusion: bool = True, progression=None) -> pd.DataFrame:
    """Propose un horaire par agent (fusion=True : tous terminaux confondus)."""
    if pointages.empty:
        return pd.DataFrame()
    if not projet.horaires:
        raise ValueError("Le projet ne contient aucun horaire : ajoutez-les dans l'onglet Projet.")
    p = pointages.copy()
    d0, jours = _base(p)
    bases = np.array([(pd.Timestamp(d) - d0).total_seconds() / 3600 for d in jours])
    wd = np.array([d.weekday() for d in jours])
    p["h"] = (p.Horodatage - d0).dt.total_seconds() / 3600
    p["Date"] = p.Horodatage.dt.date
    # terminal principal = celui où l'agent pointe le plus de jours
    site = p.groupby(["ID", "Terminal"]).Date.nunique().reset_index().sort_values("Date", ascending=False).drop_duplicates("ID").set_index("ID").Terminal
    cles = "ID" if fusion else ["Terminal", "ID"]
    groupes = list(p.groupby(cles))
    ordre = [x.upper() for x in projet.ordre_preference]

    def pri(h: Horaire) -> int:
        pre = h.prefixe.upper()
        return ordre.index(pre) if pre in ordre else len(ordre)

    rows = []
    for n, (k, x) in enumerate(groupes):
        if progression and n % 20 == 0:
            progression(n / max(1, len(groupes)))
        ts = np.sort(x.h.to_numpy())
        nd = x.Date.nunique()
        sc = {h.nom: _score(ts, bases, wd, h, projet) for h in projet.horaires}
        val = {k2: v[0] + 0.5 * v[1] - 0.1 * v[2] for k2, v in sc.items()}
        top = max(val.values())
        seuil = top - max(1.5, 0.15 * top)
        cand = sorted(projet.horaires, key=lambda h: (-(val[h.nom] >= seuil), sc[h.nom][4] if val[h.nom] >= seuil else 0, -val[h.nom], pri(h)))
        b = cand[0]
        conf, part, inex, wdc, dev = sc[b.nom]
        jours_poste = conf + part
        taux = conf / max(jours_poste, 1)
        couv = jours_poste / max(nd, 1)
        cat, prop, rem = "", "", ""
        if nd < projet.jours_min_analyse:
            cat, prop, rem = "E", "", f"{nd} jour(s) de pointage seulement : à revoir avec plus de données"
        elif couv >= 0.7 and jours_poste >= 0.6 * nd and taux >= 0.5:
            cat, prop, rem = "B", b.nom, f"Conforme {taux:.0%} des jours travaillés"
        else:
            b2 = None
            for h2 in cand[1:8]:
                c2 = sc[h2.nom][0] + sc[h2.nom][1]
                if jours_poste + c2 >= 0.7 * nd and c2 >= 0.2 * nd and abs(h2.d - b.d) >= 180:
                    b2 = h2
                    break
            if b2:
                cat, prop, rem = "C", f"{b.nom} / {b2.nom}", "Alterne deux horaires : planning à faire semaine par semaine"
            elif couv >= 0.5:
                cat, prop, rem = "D", b.nom, f"Horaire le plus proche, conforme {taux:.0%} des jours (retards ou départs anticipés fréquents)"
            else:
                cat, prop, rem = "F", "", "Pointages irréguliers : à voir avec le chef de service"
        jrs = _jours_normalises(x.Date) if cat in "BD" else []
        ident = k if fusion else k[1]
        term = site.get(ident, "") if fusion else k[0]
        autres = sorted(set(x.Terminal) - {term}) if fusion else sorted(set(p.loc[p.ID == ident, "Terminal"]) - {term})
        rows.append({
            "Site": term, "Nom": x.Nom.iloc[0] or "(Sans nom)", "ID": ident, "Service": x.Service.iloc[0],
            "Jours pointés": nd, "Horaire proposé": prop,
            "Plage": b.plage if cat in "BD" else "", "Jours de travail": jours_texte(jrs) if jrs else "",
            "Conformité": round(taux, 2) if cat in "BD" else None,
            "Catégorie": CATEGORIES[cat], "Action": "À affecter" if cat in "BD" else ("Planning semaine par semaine" if cat == "C" else "Pas d'affectation"),
            "Remarque": rem, "Pointe aussi à": ", ".join(autres),
        })
    if progression:
        progression(1.0)
    out = pd.DataFrame(rows)
    return out.sort_values(["Site", "Catégorie", "Nom"]).reset_index(drop=True)


def meilleure_option(analyse: pd.DataFrame) -> pd.DataFrame:
    """Pour une analyse par terminal : garde, pour chaque agent, le terminal où il pointe le plus."""
    if analyse.empty:
        return analyse
    a = analyse.assign(_k=analyse["Conformité"].fillna(0))
    return a.sort_values(["Jours pointés", "_k"], ascending=False).drop_duplicates("ID").drop(columns="_k").sort_values(["Site", "Catégorie", "Nom"]).reset_index(drop=True)


def synthese(analyse: pd.DataFrame) -> pd.DataFrame:
    if analyse.empty:
        return pd.DataFrame()
    t = analyse.pivot_table(index="Site", columns="Catégorie", values="ID", aggfunc="count", fill_value=0)
    t = t.reindex(columns=[c for c in CATEGORIES.values() if c in t.columns])
    t["Total"] = t.sum(axis=1)
    t.loc["Total"] = t.sum()
    return t.reset_index()


def groupes_a_affecter(analyse: pd.DataFrame) -> pd.DataFrame:
    """Regroupe les agents à affecter par (horaire, jours) : un enregistrement Schedule par groupe."""
    a = analyse[analyse.Action == "À affecter"]
    if a.empty:
        return pd.DataFrame()
    g = a.groupby(["Site", "Horaire proposé", "Jours de travail"]).agg(Agents=("ID", "count"), IDs=("ID", lambda s: ", ".join(s))).reset_index()
    return g.sort_values(["Site", "Agents"], ascending=[True, False]).reset_index(drop=True)


# ------------------------------------------------------------------ planning
def planifier(pointages: pd.DataFrame, affectations: pd.DataFrame, projet: Projet,
              debut: dt.date, fin: dt.date) -> tuple[pd.DataFrame, list[str]]:
    """Reconstitue une ligne par agent et par jour planifié (format First In Last Out).

    Entrée = premier pointage dans la fenêtre d'entrée, sortie = dernier dans la fenêtre de sortie
    (les shifts de nuit vont chercher la sortie le lendemain).
    """
    alertes = []
    p = pointages.copy()
    d0 = pd.Timestamp(debut)
    p["h"] = (p.Horodatage - d0).dt.total_seconds() / 3600
    par_id = {k: np.sort(v.h.to_numpy()) for k, v in p.groupby("ID")}
    noms = p[p.Nom != ""].groupby("ID").Nom.first().to_dict()
    servs = p[p.Service != ""].groupby("ID").Service.first().to_dict()
    jours = [d.date() for d in pd.date_range(debut, fin)]
    rows = []
    for a in affectations.itertuples(index=False):
        h = projet.horaire(a.Horaire)
        if not h:
            alertes.append(f"{a.ID} : horaire « {a.Horaire} » inconnu dans le projet")
            continue
        (ea, eb), (sa, sb) = h.fenetres(projet.fenetre_min)
        ts = par_id.get(a.ID, np.array([]))
        for d in jours:
            if d.weekday() not in a.Jours:
                continue
            base = (pd.Timestamp(d) - d0).total_seconds() / 3600
            ci = ts[(ts >= base + ea / 60) & (ts <= base + eb / 60)]
            co = ts[(ts >= base + sa / 60) & (ts <= base + sb / 60)]
            ent = int(round((ci.min() - base) * 60)) if len(ci) else None
            sor = int(round((co.max() - base) * 60)) if len(co) else None
            rows.append(dict(ID=a.ID, Nom=noms.get(a.ID) or a.Nom or "(Sans nom)", Service=servs.get(a.ID, ""), Date=d,
                             Horaire=h.nom, Debut=h.d, Fin=h.f % 1440, Entree=None if ent is None else ent % 1440,
                             Sortie=None if sor is None else sor % 1440))
    return pd.DataFrame(rows), alertes


def tableau_rotations(pointages: pd.DataFrame, analyse: pd.DataFrame) -> pd.DataFrame:
    """Heures réelles jour par jour des agents en rotation."""
    ids = set(analyse.loc[analyse["Catégorie"] == CATEGORIES["C"], "ID"])
    if not ids:
        return pd.DataFrame()
    p = pointages[pointages.ID.isin(ids)].copy()
    p["Date"] = p.Horodatage.dt.date
    g = p.groupby(["ID", "Date"]).agg(Nom=("Nom", "first"), a=("Horodatage", "min"), b=("Horodatage", "max")).reset_index()
    g["cell"] = g.a.dt.strftime("%H:%M") + " → " + g.b.dt.strftime("%H:%M")
    dates = sorted(g.Date.unique())
    g["col"] = g.Date.map(date_fr)
    piv = g.pivot_table(index=["Nom", "ID"], columns="col", values="cell", aggfunc="first")
    return piv.reindex(columns=[date_fr(d) for d in dates]).fillna("").reset_index()

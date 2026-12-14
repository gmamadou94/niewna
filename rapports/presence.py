"""Moteur de présence Nieuwna : statut de chaque agent-jour à partir des pointages, sans aucune notion de paie.

Situations gérées :
- jour planifié : À l'heure, Retard, Départ anticipé, Retard + départ anticipé ;
- journée incomplète : Entrée manquante, Sortie manquante (à justifier, ou validée par la RH) ;
- Absent (non justifié), Absence justifiée (congé, maladie, mission, formation, permission, récupération,
  télétravail…), Férié ;
- Hors planning : venu travailler un jour de repos ou non planifié ;
- shifts de nuit (sortie le lendemain), heures supplémentaires au-delà de la fin du shift.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass

import pandas as pd

from . import entrees_sorties as es
from .affectations import planifier
from .projet import Projet
from .shift import classer
from .temps import JOURS_FR, date_fr, duree, jours_depuis_texte

SUIVI = "Suivi permanent"
AUTO = "Suivi si pointages"
MODES = [SUIVI, AUTO]
PRESENT = {"À l'heure", "Retard", "Départ anticipé", "Retard + départ anticipé"}
INCOMPLET = {"Entrée manquante", "Sortie manquante"}
JUSTIFIE = "Absence justifiée"
STATUTS = ["À l'heure", "Retard", "Départ anticipé", "Retard + départ anticipé", "Entrée manquante", "Sortie manquante",
           "Absent", JUSTIFIE, "Férié", "Hors planning"]
COLONNES_AGENTS = ["ID", "Nom", "Service", "Mode", "Horaire", "Jours", "Actif"]
# codes courts pour les grilles mensuelles
CODES = {"À l'heure": "P", "Retard": "R", "Départ anticipé": "D", "Retard + départ anticipé": "RD",
         "Entrée manquante": "E?", "Sortie manquante": "S?", "Absent": "A", JUSTIFIE: "J", "Férié": "F", "Hors planning": "H"}


def mode_normalise(m) -> str:
    """Anciennes valeurs (Journalier, Mensuel, Non payé) -> modes de suivi Nieuwna."""
    m = str(m or "").strip()
    if m in MODES:
        return m
    return SUIVI if m in ("Journalier", "Mensuel") else AUTO


@dataclass
class Regles:
    heures_sup: bool = True             # compter les heures au-delà de la fin du shift
    seuil_hs_min: int = 30              # minutes au-delà de la fin du shift avant de compter des heures sup
    incomplets_presents: bool = False   # True : journée incomplète comptée présente sans validation

    @classmethod
    def depuis(cls, d: dict | None) -> "Regles":
        return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})

    def to_dict(self) -> dict:
        return asdict(self)


def preparer_agents(agents: pd.DataFrame, projet: Projet) -> tuple[pd.DataFrame, list[str]]:
    alertes = []
    a = agents.copy()
    for c in COLONNES_AGENTS:
        if c not in a:
            a[c] = True if c == "Actif" else ""
    a = a[a.Actif.fillna(True).astype(bool)].copy()
    a["ID"] = a.ID.astype(str)
    a["Mode"] = a.Mode.map(mode_normalise)
    defaut = projet.horaire_defaut or (projet.horaires[0].nom if projet.horaires else "")
    hor = []
    for i, h in zip(a.ID, a.Horaire.fillna("")):
        if h and projet.horaire(h):
            hor.append(projet.horaire(h).nom)
        else:
            if h:
                alertes.append(f"Agent {i} : horaire « {h} » inconnu, « {defaut} » utilisé")
            hor.append(defaut)
    a["Horaire"] = hor
    a["JoursL"] = a.Jours.map(jours_depuis_texte)
    a["DureeShift"] = a.Horaire.map(lambda n: (projet.horaire(n).f - projet.horaire(n).d) if projet.horaire(n) else 480)
    return a.reset_index(drop=True), alertes


def _nuit(prevu: str) -> bool:
    try:
        a, b = str(prevu).split("-")[:2]
        return b.strip()[:5] < a.strip()[:5]
    except ValueError:
        return False


def calculer(pointages: pd.DataFrame, agents: pd.DataFrame, projet: Projet, regles: Regles | None,
             debut: dt.date, fin: dt.date, validations: dict | None = None,
             aujourd_hui: dt.date | None = None, feries: set | None = None,
             conges: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Retourne (détail par agent-jour, synthèse par agent, alertes).

    `validations` : {(ID, date): True (présence validée) / False (absence validée)} pour les journées incomplètes.
    `conges` : {(ID, date): (type, ...)} absences justifiées.
    """
    regles = regles or Regles()
    validations = validations or {}
    a, alertes = preparer_agents(agents, projet)
    if not pointages.empty:
        vus = set(pointages.loc[(pointages.Horodatage.dt.date >= debut) & (pointages.Horodatage.dt.date <= fin), "ID"])
        a = a[a.ID.isin(vus) | (a.Mode == SUIVI)].reset_index(drop=True)
    else:
        a = a[a.Mode == SUIVI].reset_index(drop=True)
    if a.empty:
        return pd.DataFrame(), pd.DataFrame(), alertes + ["Aucun agent suivi sur la période."]
    borne = aujourd_hui or dt.date.today()
    if not pointages.empty:
        borne = min(borne, pointages.Horodatage.max().date())
    if fin > borne:
        alertes.append(f"Calcul arrêté au {date_fr(borne)} (dernier jour avec des pointages).")
        fin = borne
    if fin < debut:
        return pd.DataFrame(), pd.DataFrame(), alertes + ["Aucun pointage sur la période."]

    aff = pd.DataFrame({"ID": a.ID, "Nom": a.Nom, "Horaire": a.Horaire, "Jours": a.JoursL})
    p = pointages[pointages.ID.isin(set(a.ID))]
    lignes, al = planifier(p, aff, projet, debut, fin) if not p.empty or len(aff) else (pd.DataFrame(), [])
    alertes += al
    cl = classer(lignes, projet) if not lignes.empty else pd.DataFrame()

    hors = pd.DataFrame()
    pj = p[(p.Horodatage.dt.date >= debut) & (p.Horodatage.dt.date <= fin)]
    if not pj.empty:
        j = es.journalier(pj, projet)
        planifies = set(zip(cl.ID, cl.Date)) if not cl.empty else set()
        j = j[[(i, d) not in planifies for i, d in zip(j.ID, j._date)]]
        if not cl.empty:
            nuit = cl[cl.Sortie.ne("") & cl.Prévu.map(_nuit)]
            veille = {(i, d + dt.timedelta(days=1)) for i, d in zip(nuit.ID, nuit.Date)}
            j = j[[(i, d) not in veille or (pd.notna(e) and e >= 12 * 60) for i, d, e in zip(j.ID, j._date, j._entree)]]
        if not j.empty:
            hors = pd.DataFrame({
                "Nom": j.Nom, "ID": j.ID, "Service": j.Service, "Date": j._date, "Horaire": "", "Prévu": "",
                "Entrée": j["Entrée"], "Sortie": j["Sortie"], "Retard (min)": pd.NA, "Avance départ (min)": pd.NA,
                "Travaillé": j["Durée"], "Statut": "Hors planning", "_trav": j._duree, "_retard": 0, "_avance": 0})
    d = pd.concat([x for x in (cl, hors) if not x.empty], ignore_index=True) if (not cl.empty or not hors.empty) else pd.DataFrame()
    if d.empty:
        return pd.DataFrame(), pd.DataFrame(), alertes

    info = a.set_index("ID")
    d["Nom"] = d.ID.map(info.Nom).where(lambda s: s.fillna("") != "", d.Nom)
    d["Service"] = d.ID.map(info.Service).fillna("")
    d["Mode"] = d.ID.map(info.Mode)
    d["_dshift"] = d.ID.map(info.DureeShift).fillna(480)

    feries, conges = feries or set(), conges or {}
    statuts, situations = [], []
    for i, dte, st in zip(d.ID, d.Date, d.Statut):
        sit = ""
        if st == "Absent" and (i, dte) in conges:
            st, sit = JUSTIFIE, str(conges[(i, dte)][0])
        elif st == "Absent" and dte in feries:
            st, sit = "Férié", "Jour férié"
        elif st != "Absent" and (i, dte) in conges:
            sit = f"Pointé pendant : {conges[(i, dte)][0]}"
        elif st != "Absent" and dte in feries:
            sit = "Pointé un jour férié"
        statuts.append(st)
        situations.append(sit)
    d["Statut"] = statuts
    d["Situation"] = situations
    dec, compte = [], []
    for i, dte, st in zip(d.ID, d.Date, d.Statut):
        if st in PRESENT or st == "Hors planning":
            dec.append("Présent"); compte.append(1)
        elif st in INCOMPLET:
            v = validations.get((i, dte))
            if v is True:
                dec.append("Présence validée"); compte.append(1)
            elif v is False:
                dec.append("Absence validée"); compte.append(0)
            elif regles.incomplets_presents:
                dec.append("Présent (incomplet)"); compte.append(1)
            else:
                dec.append("À justifier"); compte.append(0)
        elif st == JUSTIFIE:
            dec.append("Justifiée"); compte.append(0)
        elif st == "Férié":
            dec.append("Férié"); compte.append(0)
        else:
            dec.append("Absence non justifiée"); compte.append(0)
    d["Décision"] = dec
    d["Présent"] = compte
    hs = pd.Series(0.0, index=d.index)
    if regles.heures_sup:
        trav = d._trav.fillna(0).astype(float)
        sup = (trav - d._dshift).clip(lower=0)
        sup = sup.where(sup >= regles.seuil_hs_min, 0)
        sup = sup.where(~d.Statut.eq("Hors planning"), trav)  # jour de repos travaillé : tout compte
        hs = sup.where((d["Présent"] == 1), 0)
    d["HS (min)"] = hs.round().astype(int)
    d["Jour"] = d.Date.map(lambda x: JOURS_FR[x.weekday()])
    d["_date"] = d.Date
    d = d.sort_values(["Service", "Nom", "ID", "_date"]).reset_index(drop=True)
    return d, synthese(d, a, projet.tolerance_min), alertes


def synthese(d: pd.DataFrame, agents: pd.DataFrame, tol: int) -> pd.DataFrame:
    if d.empty:
        return pd.DataFrame()
    g = d.groupby("ID", sort=False)
    plan = d[d.Statut != "Hors planning"]
    gp = plan.groupby("ID")
    out = pd.DataFrame({
        "Nom": g.Nom.first(), "Service": g.Service.first(), "Mode": g.Mode.first(),
        "Horaire": d.ID.map(agents.set_index("ID").Horaire).groupby(d.ID).first(),
        "Jours prévus": gp.size(),
        "Jours présents": gp.Statut.apply(lambda s: int((~s.isin(["Absent", JUSTIFIE, "Férié"])).sum())),
        "Absences justifiées": gp.Statut.apply(lambda s: int((s == JUSTIFIE).sum())),
        "Fériés": gp.Statut.apply(lambda s: int((s == "Férié").sum())),
        "Hors planning": g.Statut.apply(lambda s: int((s == "Hors planning").sum())),
        "Absences": gp.Statut.apply(lambda s: int((s == "Absent").sum())),
        "À justifier": g["Décision"].apply(lambda s: int((s == "À justifier").sum())),
        "Retards": gp._retard.apply(lambda s: int((s > tol).sum())),
        "Minutes de retard": gp._retard.apply(lambda s: int(s[s > tol].sum())),
        "Départs anticipés": gp._avance.apply(lambda s: int((s > tol).sum())),
        "Minutes de départ anticipé": gp._avance.apply(lambda s: int(s[s > tol].sum())),
        "_trav": g._trav.apply(lambda s: float(s.fillna(0).sum())),
        "HS (min)": g["HS (min)"].sum(),
    }).reset_index()
    for c in ("Jours prévus", "Jours présents", "Absences justifiées", "Fériés", "Absences", "Retards", "Minutes de retard",
              "Départs anticipés", "Minutes de départ anticipé"):
        out[c] = out[c].fillna(0).astype(int)
    out["Heures travaillées"] = out._trav.map(lambda m: duree(m) if m else "")
    out["Heures sup"] = out["HS (min)"].map(lambda m: duree(m) if m else "")
    dus = out["Jours prévus"] - out["Absences justifiées"] - out["Fériés"]
    out["Taux de présence %"] = (100 * out["Jours présents"] / dus.where(dus > 0)).round().fillna(0).clip(upper=100).astype(int)
    cols = ["Nom", "ID", "Service", "Mode", "Horaire", "Jours prévus", "Jours présents", "Hors planning", "Absences justifiées",
            "Fériés", "Absences", "À justifier", "Retards", "Minutes de retard", "Départs anticipés", "Minutes de départ anticipé",
            "Heures travaillées", "Heures sup", "HS (min)", "Taux de présence %", "_trav"]
    return out[cols].sort_values(["Service", "Nom"]).reset_index(drop=True)


def par_departement(s: pd.DataFrame) -> pd.DataFrame:
    if s.empty:
        return pd.DataFrame()
    x = s.assign(Service=s.Service.replace("", "(Sans service)"))
    g = x.groupby("Service").agg(**{
        "Agents": ("ID", "count"), "Jours prévus": ("Jours prévus", "sum"), "Jours présents": ("Jours présents", "sum"),
        "Absences": ("Absences", "sum"), "Absences justifiées": ("Absences justifiées", "sum"), "À justifier": ("À justifier", "sum"),
        "Retards": ("Retards", "sum"), "Départs anticipés": ("Départs anticipés", "sum"), "_trav": ("_trav", "sum"),
        "HS (min)": ("HS (min)", "sum")}).reset_index()
    g["Heures travaillées"] = g._trav.map(lambda m: duree(m) if m else "")
    g["Heures sup"] = g["HS (min)"].map(lambda m: duree(m) if m else "")
    g["Taux de présence %"] = (100 * g["Jours présents"] / g["Jours prévus"].where(g["Jours prévus"] > 0)).round().fillna(0).astype(int)
    return g.drop(columns=["_trav", "HS (min)"]).sort_values("Agents", ascending=False).reset_index(drop=True)


def detail_affichage(d: pd.DataFrame) -> pd.DataFrame:
    if d.empty:
        return d
    cols = ["Nom", "ID", "Service", "Date", "Jour", "Horaire", "Prévu", "Entrée", "Sortie", "Travaillé",
            "Retard (min)", "Avance départ (min)", "HS (min)", "Statut", "Situation", "Décision"]
    out = d[cols].copy()
    out["Date"] = out.Date.map(date_fr)
    return out

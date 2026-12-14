"""Centre de rapports RH de Nieuwna : catalogue de rapports de pointage prêts à afficher, exporter en Excel ou imprimer en PDF.

Chaque rapport est une fonction (contexte de calcul) -> (tableau, note). Le contexte contient le détail agent-jour,
la synthèse par agent, les pointages bruts, les agents et les filtres (département, agent, jour).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

from rapports import presence, shift
from rapports.temps import JOURS_FR, date_fr, duree

from . import base, calculs, indicateurs

JOURS_COURTS = ["Lu", "Ma", "Me", "Je", "Ve", "Sa", "Di"]


@dataclass
class Donnees:
    org: int
    debut: dt.date
    fin: dt.date
    d: pd.DataFrame                 # détail agent-jour (filtré)
    s: pd.DataFrame                 # synthèse par agent (filtrée)
    service: str = ""
    q: str = ""
    jour: dt.date | None = None
    _p: pd.DataFrame | None = field(default=None, repr=False)

    @property
    def pointages(self) -> pd.DataFrame:
        """Pointages bruts de la période, filtrés comme le reste."""
        if self._p is None:
            p = base.pointages(self.org, self.debut, self.fin)
            p = p[(p.Horodatage.dt.date >= self.debut) & (p.Horodatage.dt.date <= self.fin)]
            if self.service:
                p = p[p.Service.replace("", "(Sans service)") == self.service]
            if self.q:
                p = p[p.Nom.str.contains(self.q, case=False, na=False, regex=False) | p.ID.str.contains(self.q, case=False, na=False, regex=False)]
            self._p = p.reset_index(drop=True)
        return self._p

    def jour_ref(self) -> dt.date:
        """Jour demandé, sinon dernier jour de la période avec des données."""
        if self.jour:
            return self.jour
        if not self.d.empty:
            return max(self.d._date)
        return self.fin


def _min(v) -> str:
    return "" if v is None or v != v or not v else f"{int(v)}"


def _vide(msg: str = "Aucune ligne pour ces critères.") -> tuple[pd.DataFrame, str]:
    return pd.DataFrame(), msg


def _detail(x: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    t = presence.detail_affichage(x)
    return t[[c for c in cols if c in t.columns]].reset_index(drop=True)


# ============================================================ rapports journaliers
def presence_jour(D: Donnees):
    j = D.jour_ref()
    x = D.d[D.d._date == j] if not D.d.empty else D.d
    if x.empty:
        return _vide(f"Aucun agent planifié ni pointage le {date_fr(j)}.")
    t = _detail(x, ["Nom", "ID", "Service", "Horaire", "Prévu", "Entrée", "Sortie", "Travaillé", "Retard (min)", "Statut", "Situation"])
    n = len(x)
    pres = int(x.Statut.isin(presence.PRESENT | presence.INCOMPLET | {"Hors planning"}).sum())
    return t, f"{JOURS_FR[j.weekday()].capitalize()} {date_fr(j)} : {pres} présent(s) sur {n} ligne(s), {int((x.Statut == 'Absent').sum())} absent(s)."


def presents_jour(D: Donnees):
    j = D.jour_ref()
    x = D.d[(D.d._date == j) & D.d.Statut.isin(presence.PRESENT | presence.INCOMPLET | {"Hors planning"})] if not D.d.empty else D.d
    if x.empty:
        return _vide(f"Aucun présent le {date_fr(j)}.")
    return _detail(x, ["Nom", "ID", "Service", "Horaire", "Entrée", "Sortie", "Travaillé", "Statut"]), f"{len(x)} présent(s) le {date_fr(j)}."


def absents_jour(D: Donnees):
    j = D.jour_ref()
    x = D.d[(D.d._date == j) & D.d.Statut.isin(["Absent", presence.JUSTIFIE])] if not D.d.empty else D.d
    if x.empty:
        return _vide(f"Aucun absent le {date_fr(j)}.")
    nj = int((x.Statut == "Absent").sum())
    return (_detail(x, ["Nom", "ID", "Service", "Horaire", "Prévu", "Statut", "Situation"]),
            f"{len(x)} absent(s) le {date_fr(j)} dont {nj} sans justification.")


def retards_jour(D: Donnees):
    j = D.jour_ref()
    x = D.d[(D.d._date == j) & D.d.Statut.isin(["Retard", "Retard + départ anticipé"])] if not D.d.empty else D.d
    if x.empty:
        return _vide(f"Aucun retard le {date_fr(j)}.")
    x = x.sort_values("_retard", ascending=False)
    return _detail(x, ["Nom", "ID", "Service", "Horaire", "Prévu", "Entrée", "Retard (min)"]), f"{len(x)} retard(s) le {date_fr(j)}."


# ================================================================ détails période
def retards(D: Donnees):
    x = D.d[D.d.Statut.isin(["Retard", "Retard + départ anticipé"])] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucun retard sur la période.")
    x = x.sort_values(["_date", "_retard"], ascending=[True, False])
    return (_detail(x, ["Date", "Jour", "Nom", "ID", "Service", "Horaire", "Prévu", "Entrée", "Retard (min)"]),
            f"{len(x)} retard(s), {int(x._retard.sum())} minutes au total, {x.ID.nunique()} agent(s) concerné(s).")


def departs(D: Donnees):
    x = D.d[D.d.Statut.isin(["Départ anticipé", "Retard + départ anticipé"])] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucun départ anticipé sur la période.")
    x = x.sort_values(["_date", "_avance"], ascending=[True, False])
    return (_detail(x, ["Date", "Jour", "Nom", "ID", "Service", "Horaire", "Prévu", "Sortie", "Avance départ (min)"]),
            f"{len(x)} départ(s) anticipé(s), {int(x._avance.sum())} minutes au total.")


def incomplets(D: Donnees):
    x = D.d[D.d.Statut.isin(presence.INCOMPLET)] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucune journée incomplète sur la période.")
    a = int((x["Décision"] == "À justifier").sum())
    return (_detail(x.sort_values(["_date", "Nom"]), ["Date", "Jour", "Nom", "ID", "Service", "Horaire", "Prévu", "Entrée", "Sortie", "Statut", "Décision"]),
            f"{len(x)} journée(s) avec un pointage manquant, dont {a} encore à justifier (menu Anomalies).")


def absences(D: Donnees):
    x = D.d[D.d.Statut == "Absent"] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucune absence non justifiée sur la période.")
    return (_detail(x.sort_values(["Nom", "_date"]), ["Nom", "ID", "Service", "Date", "Jour", "Horaire", "Prévu"]),
            f"{len(x)} jour(s) d'absence non justifiée, {x.ID.nunique()} agent(s).")


def justifiees(D: Donnees):
    x = D.d[D.d.Statut == presence.JUSTIFIE] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucune absence justifiée sur la période.")
    rec = x.groupby("Situation").agg(Jours=("ID", "size"), Agents=("ID", "nunique")).sort_values("Jours", ascending=False)
    resume = ", ".join(f"{k} : {int(r.Jours)} j" for k, r in rec.iterrows())
    return (_detail(x.sort_values(["Situation", "Nom", "_date"]), ["Situation", "Nom", "ID", "Service", "Date", "Jour"]),
            f"{len(x)} jour(s) justifié(s) — {resume}.")


def justifiees_types(D: Donnees):
    x = D.d[D.d.Statut == presence.JUSTIFIE] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucune absence justifiée sur la période.")
    t = x.groupby(["Situation"]).agg(**{"Jours": ("ID", "size"), "Agents": ("ID", "nunique")}).reset_index()
    t = t.rename(columns={"Situation": "Type d'absence"}).sort_values("Jours", ascending=False)
    return t.reset_index(drop=True), "Répartition des absences justifiées par type sur la période."


def conflits(D: Donnees):
    x = D.d[D.d.Situation.fillna("").str.startswith("Pointé")] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucun pointage pendant une absence justifiée ou un jour férié.")
    return (_detail(x.sort_values(["_date", "Nom"]), ["Date", "Jour", "Nom", "ID", "Service", "Entrée", "Sortie", "Travaillé", "Statut", "Situation"]),
            f"{len(x)} journée(s) pointée(s) alors qu'une absence justifiée ou un férié était enregistré : congé à annuler, mission sur site, ou erreur de saisie.")


def heures_sup(D: Donnees):
    x = D.d[D.d["HS (min)"] > 0] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucune heure supplémentaire sur la période (voir le seuil dans Règles de présence).")
    t = _detail(x.sort_values(["Nom", "_date"]), ["Nom", "ID", "Service", "Date", "Jour", "Horaire", "Prévu", "Entrée", "Sortie", "Travaillé", "HS (min)", "Statut"])
    t["Heures sup"] = x.sort_values(["Nom", "_date"])["HS (min)"].map(duree).values
    return t, f"{duree(int(x['HS (min)'].sum()))} d'heures au-delà des shifts, {x.ID.nunique()} agent(s)."


def hors_planning(D: Donnees):
    x = D.d[D.d.Statut == "Hors planning"] if not D.d.empty else D.d
    if x.empty:
        return _vide("Aucun travail hors planning sur la période.")
    return (_detail(x.sort_values(["_date", "Nom"]), ["Date", "Jour", "Nom", "ID", "Service", "Entrée", "Sortie", "Travaillé"]),
            f"{len(x)} journée(s) travaillée(s) un jour de repos ou non planifié.")


# =============================================================== récapitulatifs
COLS_RECAP = ["Nom", "ID", "Service", "Horaire", "Jours prévus", "Jours présents", "Absences", "Absences justifiées", "Fériés",
              "À justifier", "Retards", "Minutes de retard", "Départs anticipés", "Hors planning", "Heures travaillées", "Heures sup",
              "Taux de présence %"]


def recap_agent(D: Donnees):
    if D.s.empty:
        return _vide()
    return D.s[[c for c in COLS_RECAP if c in D.s.columns]].reset_index(drop=True), f"{len(D.s)} agent(s) suivis sur la période."


def recap_departement(D: Donnees):
    if D.s.empty:
        return _vide()
    return presence.par_departement(D.s), "Totaux et taux de présence par département (site)."


def grille(D: Donnees):
    if D.d.empty:
        return _vide()
    x = D.d
    dates = sorted(x._date.unique())
    cols = [f"{JOURS_COURTS[v.weekday()]} {v:%d}" for v in dates]
    g = x.assign(code=x.Statut.map(presence.CODES).fillna("?"), col=x._date.map(lambda v: f"{JOURS_COURTS[v.weekday()]} {v:%d}"))
    piv = g.pivot_table(index=["Nom", "ID", "Service"], columns="col", values="code", aggfunc="first").reindex(columns=cols).fillna("")
    st = g.groupby(["Nom", "ID", "Service"]).agg(**{
        "P": ("Statut", lambda v: int(v.isin(presence.PRESENT | presence.INCOMPLET | {"Hors planning"}).sum())),
        "A": ("Statut", lambda v: int((v == "Absent").sum())),
        "J": ("Statut", lambda v: int((v == presence.JUSTIFIE).sum())),
        "R": ("Statut", lambda v: int(v.isin(["Retard", "Retard + départ anticipé"]).sum()))})
    t = piv.join(st).reset_index().sort_values(["Service", "Nom"]).reset_index(drop=True)
    legende = " · ".join(f"{c} = {s}" for s, c in presence.CODES.items())
    return t, f"Codes : {legende}. Case vide = jour non planifié."


def heures(D: Donnees):
    if D.s.empty:
        return _vide()
    s = D.s
    jours = (s["Jours présents"] + s["Hors planning"]).where(lambda v: v > 0)
    t = pd.DataFrame({"Nom": s.Nom, "ID": s.ID, "Service": s.Service, "Jours travaillés": (s["Jours présents"] + s["Hors planning"]).astype(int),
                      "Heures travaillées": s["Heures travaillées"],
                      "Moyenne par jour": (s._trav / jours).map(lambda m: duree(m) if m == m and m else ""),
                      "Heures sup": s["Heures sup"], "Minutes de retard": s["Minutes de retard"],
                      "Minutes de départ anticipé": s["Minutes de départ anticipé"]})
    return t.reset_index(drop=True), f"{duree(int(s._trav.sum()))} travaillées au total."


def ponctualite(D: Donnees):
    if D.d.empty:
        return _vide()
    x = D.d[D.d.Statut.isin(presence.PRESENT)]
    if x.empty:
        return _vide("Aucune journée complète sur la période.")
    g = x.groupby(["ID"]).agg(Nom=("Nom", "first"), Service=("Service", "first"), Jours=("Statut", "size"),
                               **{"À l'heure": ("Statut", lambda v: int((v == "À l'heure").sum())),
                                  "Retards": ("Statut", lambda v: int(v.isin(["Retard", "Retard + départ anticipé"]).sum())),
                                  "Minutes de retard": ("_retard", "sum"), "Départs anticipés": ("Statut", lambda v: int(v.isin(["Départ anticipé", "Retard + départ anticipé"]).sum()))})
    g["Ponctualité %"] = (100 * g["À l'heure"] / g.Jours).round().astype(int)
    g["Retard moyen (min)"] = (g["Minutes de retard"] / g.Retards.where(g.Retards > 0)).round().fillna(0).astype(int)
    g = g.reset_index().sort_values(["Ponctualité %", "Minutes de retard"], ascending=[False, True]).reset_index(drop=True)
    g.insert(0, "Rang", range(1, len(g) + 1))
    return g[["Rang", "Nom", "ID", "Service", "Jours", "À l'heure", "Retards", "Minutes de retard", "Retard moyen (min)", "Départs anticipés", "Ponctualité %"]], \
        "Classement sur les journées complètes (entrée et sortie pointées)."


def assiduite(D: Donnees):
    if D.d.empty:
        return _vide()
    t = indicateurs.par_agent(D.d, base.regles(D.org).seuil_hs_min, base.projet(D.org).tolerance_min)
    if t.empty:
        return _vide()
    cols = [c for c in t.columns if not str(c).startswith("_")]
    return t[cols].sort_values("Indice de Bradford", ascending=False).reset_index(drop=True), \
        "Indice de Bradford = (nombre d'épisodes d'absence)² × jours d'absence. Seuils usuels : 51 à surveiller, 125 entretien, 400 action."


def shifts(D: Donnees):
    if D.d.empty:
        return _vide()
    plan = D.d[D.d.Statut != "Hors planning"]
    return shift.synthese_par_shift(plan, base.projet(D.org)), "Présence, retards et ponctualité par horaire (shift)."


def evolution(D: Donnees):
    if D.d.empty:
        return _vide()
    x = D.d
    rows = []
    for j, y in x.groupby("_date"):
        plan = y[y.Statut != "Hors planning"]
        dus = int((~plan.Statut.isin([presence.JUSTIFIE, "Férié"])).sum())
        pres = int(plan.Statut.isin(presence.PRESENT | presence.INCOMPLET).sum())
        rows.append({"Date": date_fr(j), "Jour": JOURS_FR[j.weekday()], "Planifiés": len(plan), "Présents": pres,
                     "Absents": int((plan.Statut == "Absent").sum()), "Justifiés": int((plan.Statut == presence.JUSTIFIE).sum()),
                     "Retards": int(plan.Statut.isin(["Retard", "Retard + départ anticipé"]).sum()),
                     "Incomplets": int(plan.Statut.isin(presence.INCOMPLET).sum()), "Hors planning": int((y.Statut == "Hors planning").sum()),
                     "Taux de présence %": round(100 * pres / dus) if dus else 0})
    return pd.DataFrame(rows), "Une ligne par jour de la période."


# ============================================================== pointages bruts
def premier_dernier(D: Donnees):
    p = D.pointages
    if p.empty:
        return _vide("Aucun pointage sur la période.")
    g = p.assign(_j=p.Horodatage.dt.date).groupby(["ID", "_j"]).agg(
        Nom=("Nom", "first"), Service=("Service", "first"), Premier=("Horodatage", "min"), Dernier=("Horodatage", "max"),
        Passages=("Horodatage", "size"), Lecteurs=("Terminal", lambda v: ", ".join(sorted({str(t) for t in v if str(t)}))))
    g = g.reset_index().sort_values(["_j", "Nom"])
    amp = (g.Dernier - g.Premier).dt.total_seconds() / 60
    t = pd.DataFrame({"Date": g._j.map(date_fr), "Jour": g._j.map(lambda v: JOURS_FR[v.weekday()]), "Nom": g.Nom, "ID": g.ID,
                      "Service": g.Service, "Premier passage": g.Premier.dt.strftime("%H:%M"), "Dernier passage": g.Dernier.dt.strftime("%H:%M"),
                      "Amplitude": amp.map(lambda m: duree(m) if m else ""), "Passages": g.Passages, "Lecteurs": g.Lecteurs})
    return t.reset_index(drop=True), "Premier et dernier passage de chaque jour calendaire, quel que soit le planning (rapport « first in / last out »)."


def bruts(D: Donnees):
    p = D.pointages
    if p.empty:
        return _vide("Aucun pointage sur la période.")
    t = pd.DataFrame({"Date": p.Horodatage.dt.strftime("%d/%m/%Y"), "Heure": p.Horodatage.dt.strftime("%H:%M:%S"), "Nom": p.Nom, "ID": p.ID,
                      "Service": p.Service, "Lecteur": p.Terminal, "Sens": p.Sens,
                      "Source": p.Fichier.str.replace(r"^\d{8}_\d{6}_", "", regex=True)})
    return t.sort_values(["Date", "Heure"]).reset_index(drop=True), f"{len(t)} pointage(s) enregistrés."


def par_lecteur(D: Donnees):
    p = D.pointages
    if p.empty:
        return _vide("Aucun pointage sur la période.")
    x = p.assign(Lecteur=p.Terminal.replace("", "(Lecteur non précisé)"), _j=p.Horodatage.dt.date)
    t = x.groupby("Lecteur").agg(Pointages=("ID", "size"), Agents=("ID", "nunique"), Jours=("_j", "nunique"),
                                 Premier=("Horodatage", "min"), Dernier=("Horodatage", "max")).reset_index()
    t["Moyenne par jour"] = (t.Pointages / t.Jours).round(1)
    t["Premier"] = t.Premier.dt.strftime("%d/%m/%Y %H:%M")
    t["Dernier"] = t.Dernier.dt.strftime("%d/%m/%Y %H:%M")
    return t.sort_values("Pointages", ascending=False).reset_index(drop=True), "Activité de chaque lecteur / site sur la période (utile pour repérer un lecteur hors ligne)."


def multi_sites(D: Donnees):
    p = D.pointages
    if p.empty:
        return _vide("Aucun pointage sur la période.")
    x = p[p.Terminal.ne("") & p.Terminal.ne("Saisie manuelle")]
    g = x.groupby("ID").agg(Nom=("Nom", "first"), Service=("Service", "first"), Lecteurs=("Terminal", "nunique"),
                            Liste=("Terminal", lambda v: ", ".join(f"{k} ({n})" for k, n in v.value_counts().items())))
    g = g[g.Lecteurs > 1].reset_index().sort_values("Lecteurs", ascending=False)
    if g.empty:
        return _vide("Aucun agent n'a pointé sur plusieurs lecteurs.")
    return g.rename(columns={"Liste": "Lecteurs utilisés (nombre de pointages)"}).reset_index(drop=True), \
        "Agents ayant pointé sur plusieurs lecteurs : mobilité, remplacement ou erreur d'affectation."


def sans_pointage(D: Donnees):
    a = base.agents(D.org)
    a = a[a.Actif]
    if D.service:
        a = a[a.Service.replace("", "(Sans service)") == D.service]
    if D.q:
        a = a[a.Nom.str.contains(D.q, case=False, na=False, regex=False) | a.ID.str.contains(D.q, case=False, na=False, regex=False)]
    vus = set(D.pointages.ID)
    x = a[~a.ID.isin(vus)]
    if x.empty:
        return _vide("Tous les agents actifs ont pointé au moins une fois sur la période.")
    return x[["Nom", "ID", "Service", "Mode", "Horaire", "Jours"]].rename(columns={"Mode": "Suivi"}).reset_index(drop=True), \
        f"{len(x)} agent(s) actif(s) sans aucun pointage : départ, congé long, badge non enrôlé ou mauvais matricule."


def corrections(D: Donnees):
    p = D.pointages
    man = p[p.Fichier == "Saisie manuelle"]
    rows = [{"Type": "Pointage saisi", "Date": r.Horodatage.strftime("%d/%m/%Y"), "Heure": r.Horodatage.strftime("%H:%M"), "Nom": r.Nom,
             "ID": r.ID, "Détail": f"{r.Sens} — {r.Resultat}"} for r in man.itertuples()]
    ids = set(D.d.ID) if not D.d.empty else set()
    for (i, j), v in base.decisions(D.org).items():
        dj = dt.date.fromisoformat(j)
        if D.debut <= dj <= D.fin and (not ids or i in ids):
            rows.append({"Type": "Présence validée" if v["payer"] else "Absence validée", "Date": date_fr(dj), "Heure": "",
                         "Nom": "", "ID": i, "Détail": f"par {v['par']} le {str(v['le'])[:16]}" + (f" — {v['motif']}" if v.get("motif") else "")})
    if not rows:
        return _vide("Aucune correction manuelle sur la période.")
    t = pd.DataFrame(rows)
    noms = dict(zip(D.d.ID, D.d.Nom)) if not D.d.empty else {}
    t["Nom"] = [n or noms.get(i, "") for n, i in zip(t.Nom, t.ID)]
    return t, "Traçabilité : pointages ajoutés à la main et décisions prises sur les journées incomplètes."


# ================================================================== catalogue
CATALOGUE = {
    "Journalier": [
        ("presence_jour", "Feuille de présence du jour", "Tous les agents attendus un jour donné, avec heures et statut.", presence_jour, True),
        ("presents_jour", "Présents du jour", "Agents ayant pointé ce jour-là.", presents_jour, True),
        ("absents_jour", "Absents du jour", "Absents justifiés et non justifiés d'un jour.", absents_jour, True),
        ("retards_jour", "Retardataires du jour", "Arrivées après le début du shift + tolérance.", retards_jour, True),
    ],
    "Retards, départs et anomalies": [
        ("retards", "Détail des retards", "Chaque retard de la période avec les minutes.", retards, False),
        ("departs", "Départs anticipés", "Sorties avant la fin du shift.", departs, False),
        ("incomplets", "Pointages manquants", "Entrées ou sorties non pointées et leur décision.", incomplets, False),
        ("ponctualite", "Classement de ponctualité", "Taux d'arrivée à l'heure par agent.", ponctualite, False),
    ],
    "Absences": [
        ("absences", "Absences non justifiées", "Jours planifiés sans pointage ni justificatif.", absences, False),
        ("justifiees", "Absences justifiées (détail)", "Congés, maladie, mission, formation, permission…", justifiees, False),
        ("justifiees_types", "Absences justifiées par type", "Nombre de jours et d'agents par type.", justifiees_types, False),
        ("conflits", "Pointages pendant une absence", "Agents venus alors qu'un congé, une mission ou un férié était saisi.", conflits, False),
        ("assiduite", "Assiduité et indice de Bradford", "Épisodes d'absence, absentéisme, niveau d'alerte.", assiduite, False),
        ("sans_pointage", "Agents sans aucun pointage", "Agents actifs qui n'ont jamais pointé sur la période.", sans_pointage, False),
    ],
    "Temps de travail": [
        ("heures", "Heures travaillées par agent", "Total, moyenne par jour, heures sup.", heures, False),
        ("heures_sup", "Heures supplémentaires (détail)", "Journées au-delà de la fin du shift.", heures_sup, False),
        ("hors_planning", "Travail hors planning", "Jours de repos ou non planifiés travaillés.", hors_planning, False),
        ("shifts", "Synthèse par shift", "Présence et ponctualité par horaire.", shifts, False),
    ],
    "Récapitulatifs": [
        ("recap_agent", "Récapitulatif mensuel par agent", "Jours prévus, présents, absences, retards, heures.", recap_agent, False),
        ("grille", "Grille de présence (agents × jours)", "Codes P / R / A / J… pour chaque jour, prête à afficher.", grille, False),
        ("recap_departement", "Récapitulatif par département", "Totaux et taux de présence par site ou service.", recap_departement, False),
        ("evolution", "Évolution jour par jour", "Présents, absents, retards et taux pour chaque jour.", evolution, False),
    ],
    "Pointages et lecteurs": [
        ("premier_dernier", "Premier et dernier passage", "First in / last out par agent et par jour.", premier_dernier, False),
        ("bruts", "Journal des pointages bruts", "Chaque passage enregistré par les lecteurs.", bruts, False),
        ("par_lecteur", "Activité par lecteur", "Pointages et agents par lecteur / site.", par_lecteur, False),
        ("multi_sites", "Agents sur plusieurs lecteurs", "Mobilité ou erreurs d'affectation.", multi_sites, False),
        ("corrections", "Corrections et validations", "Saisies manuelles et décisions de la RH.", corrections, False),
    ],
}
RAPPORTS = {k: dict(cle=k, titre=t, description=desc, fonction=f, jour=j, categorie=cat)
            for cat, liste in CATALOGUE.items() for k, t, desc, f, j in liste}


def donnees(org: int, debut: dt.date, fin: dt.date, service: str = "", q: str = "", jour: dt.date | None = None) -> Donnees:
    d, s, _ = calculs.calcul(org, debut, fin)
    if not d.empty and service:
        d = d[d.Service.replace("", "(Sans service)") == service]
    if not d.empty and q:
        d = d[d.Nom.str.contains(q, case=False, na=False, regex=False) | d.ID.str.contains(q, case=False, na=False, regex=False)]
    if not s.empty:
        s = s[s.ID.isin(set(d.ID))] if not d.empty else s.iloc[0:0]
    return Donnees(org, debut, fin, d, s, service, q, jour)


def produire(cle: str, D: Donnees) -> tuple[pd.DataFrame, str]:
    t, note = RAPPORTS[cle]["fonction"](D)
    if not t.empty:
        t = t[[c for c in t.columns if not str(c).startswith("_")]]
        for c in t.columns:
            if str(t[c].dtype) in ("Int64", "Float64"):
                t[c] = t[c].astype(object).where(t[c].notna(), "")
    return t, note

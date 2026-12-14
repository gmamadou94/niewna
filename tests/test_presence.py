"""Moteur de présence Nieuwna : situations (justifiée, férié, incomplet validé, hors planning, heures sup)."""
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rapports import presence  # noqa: E402
from rapports.projet import Projet  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent


def _projet():
    return Projet.charger(RACINE / "projets" / "Exemple_bureau.json")


def _p(lignes):
    return pd.DataFrame([{"ID": i, "Nom": n, "Service": "S", "Horodatage": pd.Timestamp(t), "Terminal": "Porte", "Sens": "",
                          "Fichier": "f", "Lecteur": "", "Resultat": ""} for i, n, t in lignes])


def test_situations():
    pr = _projet()
    h = pr.horaire_defaut or pr.horaires[0].nom
    hd = pr.horaire(h)
    deb, fin = f"{hd.d // 60:02d}:{hd.d % 60:02d}", f"{hd.f // 60:02d}:{hd.f % 60:02d}"
    agents = pd.DataFrame([{"ID": "1", "Nom": "A", "Service": "S", "Mode": "Mensuel", "Horaire": h, "Jours": "Lun-Ven", "Actif": True},
                           {"ID": "2", "Nom": "B", "Service": "S", "Mode": "Non payé", "Horaire": h, "Jours": "Lun-Ven", "Actif": True}])
    # lundi 2 : A à l'heure ; mardi 3 : A sortie manquante ; mercredi 4 : A en mission ; jeudi 5 : férié ;
    # vendredi 6 : A reste 2 h de plus ; samedi 7 : A vient (hors planning) ; B ne pointe qu'une fois le lundi
    p = _p([("1", "A", f"2026-11-02 {deb}"), ("1", "A", f"2026-11-02 {fin}"), ("1", "A", f"2026-11-03 {deb}"),
            ("1", "A", f"2026-11-06 {deb}"), ("1", "A", f"2026-11-06 {hd.f // 60 + 2:02d}:{hd.f % 60:02d}"),
            ("1", "A", "2026-11-07 09:00"), ("1", "A", "2026-11-07 12:00"), ("2", "B", f"2026-11-02 {deb}"), ("2", "B", f"2026-11-02 {fin}")])
    conges = {("1", dt.date(2026, 11, 4)): ("Mission", "")}
    d, s, _ = presence.calculer(p, agents, pr, presence.Regles(seuil_hs_min=30), dt.date(2026, 11, 2), dt.date(2026, 11, 7),
                                validations={}, aujourd_hui=dt.date(2026, 12, 31), feries={dt.date(2026, 11, 5)}, conges=conges)
    a = d[d.ID == "1"].set_index("_date")
    assert presence.mode_normalise("Mensuel") == presence.SUIVI and presence.mode_normalise("Non payé") == presence.AUTO
    assert a.loc[dt.date(2026, 11, 2), "Statut"] == "À l'heure"
    assert a.loc[dt.date(2026, 11, 3), "Décision"] == "À justifier"
    assert a.loc[dt.date(2026, 11, 4), "Statut"] == presence.JUSTIFIE and a.loc[dt.date(2026, 11, 4), "Situation"] == "Mission"
    assert a.loc[dt.date(2026, 11, 5), "Statut"] == "Férié"
    assert a.loc[dt.date(2026, 11, 6), "HS (min)"] == 120
    assert a.loc[dt.date(2026, 11, 7), "Statut"] == "Hors planning" and a.loc[dt.date(2026, 11, 7), "HS (min)"] == 180
    sa = s.set_index("ID").loc["1"]
    assert sa["Absences justifiées"] == 1 and sa["Fériés"] == 1 and sa["À justifier"] == 1 and sa["Absences"] == 0
    # B (suivi si pointages) a pointé : il est suivi, et absent les autres jours ouvrés hors férié
    sb = s.set_index("ID").loc["2"]
    assert sb["Absences"] == 3
    # validation de la journée incomplète
    d2, s2, _ = presence.calculer(p, agents, pr, presence.Regles(), dt.date(2026, 11, 2), dt.date(2026, 11, 7),
                                  validations={("1", dt.date(2026, 11, 3)): True}, aujourd_hui=dt.date(2026, 12, 31),
                                  feries={dt.date(2026, 11, 5)}, conges=conges)
    assert d2[(d2.ID == "1") & (d2._date == dt.date(2026, 11, 3))]["Décision"].iloc[0] == "Présence validée"
    assert s2.set_index("ID").loc["1", "À justifier"] == 0

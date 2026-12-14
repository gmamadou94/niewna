"""Tests du moteur sur des données fictives (aucune donnée réelle d'agent)."""
import datetime as dt
import random
import sys
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rapports import affectations as af  # noqa: E402
from rapports import entrees_sorties as es  # noqa: E402
from rapports import excel, lecture, mensuel, shift  # noqa: E402
from rapports.projet import Horaire, Projet  # noqa: E402
from rapports.temps import jours_depuis_texte, jours_texte  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent


@pytest.fixture
def projet():
    return Projet.charger(RACINE / "projets" / "DEMDIKK.json")


def export_access_record(chemin: Path, lignes):
    """Écrit un fichier au format Access Record Retrieval (7 lignes d'en-tête comme Hik-Connect)."""
    wb = Workbook()
    ws = wb.active
    for i in range(7):
        ws.append([f"Ligne d'en-tête {i}"])
    ws.append(["Name", "ID", "Card No.", "Department", "Time(Client Time)", "Access Point", "Card Reader",
               "Authentication Result", "Authentication Type", "Attendance Type", "Direction"])
    for nom, ident, serv, t, term, res in lignes:
        ws.append([nom, ident, "", serv, t.strftime("%Y-%m-%d %H:%M:%S"), term, "Lecteur 01", res, "Fingerprint", "", "None"])
    wb.save(chemin)


def generer(tmp_path):
    random.seed(3)
    lignes = []
    for jour in pd.date_range("2026-11-02", "2026-11-27"):
        if jour.weekday() >= 5:
            continue
        # agent de jour 08:00-17:00 (ATC Brigade 1)
        lignes.append(("Agent Jour", "T001", "ATELIER", jour + pd.Timedelta(hours=7, minutes=50 + random.randint(0, 15)), "POINTAGE A", "Authorization"))
        lignes.append(("Agent Jour", "T001", "ATELIER", jour + pd.Timedelta(hours=17, minutes=random.randint(0, 10)), "POINTAGE B", "Authorization"))
        # agent de nuit 19:00-02:20 (DT Brigade 10)
        lignes.append(("Agent Nuit", "T002", "DEPOT", jour + pd.Timedelta(hours=18, minutes=45), "POINTAGE A", "Authorization"))
        lignes.append(("Agent Nuit", "T002", "DEPOT", jour + pd.Timedelta(days=1, hours=2, minutes=14), "POINTAGE A", "Authorization"))
        # agent en rotation : semaines paires le matin, impaires le soir
        if jour.isocalendar().week % 2 == 0:
            a, b = 5 * 60, 12 * 60 + 25
        else:
            a, b = 16 * 60, 23 * 60 + 25
        lignes.append(("Agent Rotation", "T003", "DEPOT", jour + pd.Timedelta(minutes=a), "POINTAGE A", "Authorization"))
        lignes.append(("Agent Rotation", "T003", "DEPOT", jour + pd.Timedelta(minutes=b), "POINTAGE A", "Authorization"))
    lignes.append(("Agent Jour", "T001", "ATELIER", pd.Timestamp("2026-11-03 12:00"), "POINTAGE A", "No Permission"))
    chemin = tmp_path / "access.xlsx"
    export_access_record(chemin, lignes)
    return chemin


def test_jours_texte():
    assert jours_texte([0, 1, 2, 3, 4]) == "Lun-Ven"
    assert jours_depuis_texte("Lun-Sam") == [0, 1, 2, 3, 4, 5]
    assert jours_depuis_texte("7j/7") == list(range(7))
    assert jours_depuis_texte("Jeu, Ven, Sam, Dim") == [3, 4, 5, 6]


def test_horaire_nuit():
    h = Horaire("Nuit", "22:00", "05:00")
    assert h.nuit and h.f == 29 * 60


def test_lecture_et_entrees_sorties(tmp_path, projet):
    ok, ko = lecture.lire_pointages([str(generer(tmp_path))])
    assert len(ko) == 1 and ok.ID.nunique() == 3
    j = es.journalier(ok, projet, fusion=True)
    jour = j[j.ID == "T001"]
    assert (jour.Statut == "OK").all()          # deux terminaux fusionnés : journées complètes
    j2 = es.journalier(ok, projet, fusion=False)
    assert (j2[j2.ID == "T001"].Statut != "OK").all()  # par terminal : entrée d'un côté, sortie de l'autre
    assert not es.grille(j).empty and not es.recapitulatif(j).empty


def test_analyse_affectations(tmp_path, projet):
    ok, _ = lecture.lire_pointages([str(generer(tmp_path))])
    a = af.analyser(ok, projet).set_index("ID")
    assert a.loc["T001", "Horaire proposé"] in ("ATC Brigade 1", "DG Brigade 1", "CA Brigade 2", "CU Brigade 2")
    assert a.loc["T001", "Jours de travail"] == "Lun-Ven"
    assert a.loc["T002", "Horaire proposé"] == "DT Brigade 10"
    assert a.loc["T003", "Catégorie"].startswith("C.")


def test_planification_rapport_mensuel(tmp_path, projet):
    ok, _ = lecture.lire_pointages([str(generer(tmp_path))])
    affs = pd.DataFrame([dict(ID="T001", Nom="", Horaire="ATC Brigade 1", Jours=[0, 1, 2, 3, 4]),
                         dict(ID="T002", Nom="", Horaire="DT Brigade 10", Jours=[0, 1, 2, 3, 4])])
    lignes, alertes = af.planifier(ok, affs, projet, dt.date(2026, 11, 2), dt.date(2026, 11, 27))
    assert not alertes
    c = shift.classer(lignes, projet)
    nuit = c[c.ID == "T002"]
    assert (nuit.Statut == "À l'heure").all()    # sortie à 02:14 le lendemain bien rattachée
    m = mensuel.par_agent(c, projet.tolerance_min).set_index("ID")
    assert m.loc["T001", "Jours planifiés"] == 20 and m.loc["T001", "Absences"] == 0
    s = shift.synthese_par_shift(c, projet)
    assert set(s.Shift) == {"ATC Brigade 1", "DT Brigade 10"}
    excel.exporter(str(tmp_path / "sortie.xlsx"), [("Détail", shift.pour_affichage(c), "")], "Test")


def test_lecture_first_in_last_out(tmp_path, projet):
    wb = Workbook()
    ws = wb.active
    for i in range(7):
        ws.append([f"Ligne {i}"])
    ws.append(["First Name", "Last Name", "ID", "Department", "Date", "Timetable", "Work Start Time", "Work End Time", "First Check-In", "Last Check-Out"])
    ws.append(["A", "Un", "X1", "S", "2026-12-01", "ATC Brigade 1", "08:00:00", "17:00:00", "08:31:00", "16:20:00"])
    ws.append(["A", "Deux", "X2", "S", "2026-12-01", "DT Brigade 10", "19:00:00", "02:20:00", "-", "-"])
    p = tmp_path / "filo.xlsx"
    wb.save(p)
    c = shift.classer(lecture.lire_filo(str(p)), projet).set_index("ID")
    assert c.loc["X1", "Statut"] == "Retard + départ anticipé"
    assert c.loc["X2", "Statut"] == "Absent"

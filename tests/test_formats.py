"""Le lecteur universel sur des exports types de plusieurs marques (données fictives)."""
import sys
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rapports import entrees_sorties as es  # noqa: E402
from rapports import import_universel as imp  # noqa: E402
from rapports import lecture  # noqa: E402
from rapports.projet import Projet  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent


def xlsx(chemin, lignes):
    wb = Workbook()
    ws = wb.active
    for l in lignes:
        ws.append(l)
    wb.save(chemin)
    return str(chemin)


def texte(chemin, contenu, enc="utf-8"):
    Path(chemin).write_text(contenu, encoding=enc)
    return str(chemin)


def lire(chemin):
    ok, ko = lecture.lire_pointages([chemin])
    return ok, ko


def heures(ok, ident):
    return ok[ok.ID == ident].Horodatage.dt.strftime("%Y-%m-%d %H:%M").tolist()


def test_hik_transaction_csv(tmp_path):
    c = texte(tmp_path / "hik.csv", "Person ID,Name,Department,Time,Attendance Status,Attendance Check Point,Custom Name,Data Source\n"
              "'00000005,MAME DIOUF,New Organization,2025-11-03 08:54:08,None,elof_Door1_Entrance Card Reader1,-,Original Records\n"
              "'00000005,MAME DIOUF,New Organization,2025-11-03 17:26:41,None,elof_Door1_Entrance Card Reader1,-,Original Records\n")
    ok, _ = lire(c)
    assert heures(ok, "00000005") == ["2025-11-03 08:54", "2025-11-03 17:26"]
    assert ok.Terminal.iloc[0].startswith("elof_Door1")


def test_zkteco_attlog_dat(tmp_path):
    c = texte(tmp_path / "1_attlog.dat", "      101\t2025-11-03 08:01:22\t1\t0\t1\t0\n      101\t2025-11-03 17:05:10\t1\t1\t1\t0\n"
              "      102\t2025-11-03 07:58:00\t1\t0\t1\t0\n      102\t2025-11-04 08:10:00\t1\t0\t1\t0\n")
    ok, _ = lire(c)
    assert heures(ok, "101") == ["2025-11-03 08:01", "2025-11-03 17:05"]
    assert len(ok) == 4


def test_zkteco_excel_jour_mois(tmp_path):
    c = xlsx(tmp_path / "zk.xlsx", [["Department", "Name", "No.", "Date/Time", "Location ID", "ID Number", "VerifyCode", "State"],
                                     ["RH", "AWA LO", "11", "13/11/2025 08:31:20", 1, "", "FP", "C/In"],
                                     ["RH", "AWA LO", "11", "13/11/2025 17:33:31", 1, "", "FP", "C/Out"]])
    ok, _ = lire(c)
    assert heures(ok, "11") == ["2025-11-13 08:31", "2025-11-13 17:33"]
    assert ok.Sens.tolist() == ["Entrée", "Sortie"]


def test_suprema_biostar_refus(tmp_path):
    c = texte(tmp_path / "biostar.csv", "Date,Door,User ID,User,Event\n"
              "2025/11/03 08:01:02,Porte principale,2001,Jean Ndiaye,1:1 authentication succeeded (Fingerprint)\n"
              "2025/11/03 12:00:00,Porte principale,2001,Jean Ndiaye,Access denied (Invalid time)\n"
              "2025/11/03 17:10:40,Porte principale,2001,Jean Ndiaye,1:1 authentication succeeded (Fingerprint)\n")
    ok, ko = lire(c)
    assert len(ok) == 2 and len(ko) == 1
    assert ok.Terminal.iloc[0] == "Porte principale"


def test_dahua(tmp_path):
    c = xlsx(tmp_path / "dahua.xlsx", [["No.", "Person ID", "Name", "Card No.", "Time", "Door", "Status", "Result"],
                                        [1, "A12", "Fatou Sow", "998877", "2025-11-03 08:15:00", "Door1", "Entry", "Success"],
                                        [2, "A12", "Fatou Sow", "998877", "2025-11-03 17:02:00", "Door1", "Exit", "Success"],
                                        [3, "A12", "Fatou Sow", "998877", "2025-11-03 18:00:00", "Door1", "Entry", "Failed"]])
    ok, ko = lire(c)
    assert heures(ok, "A12") == ["2025-11-03 08:15", "2025-11-03 17:02"] and len(ko) == 1


def test_anviz_date_heure_separees(tmp_path):
    c = texte(tmp_path / "anviz.csv", "ID;Name;Date;Time;Status\n7;Moussa Fall;03/11/2025;07:59:10;In\n7;Moussa Fall;03/11/2025;16:01:00;Out\n", "cp1252")
    ok, _ = lire(c)
    assert heures(ok, "7") == ["2025-11-03 07:59", "2025-11-03 16:01"]


def test_format_americain_ampm(tmp_path):
    c = texte(tmp_path / "us.csv", "Employee ID,Employee Name,Punch Time\nE1,Ann Lee,11/13/2025 8:01 AM\nE1,Ann Lee,11/13/2025 5:15 PM\n")
    ok, _ = lire(c)
    assert heures(ok, "E1") == ["2025-11-13 08:01", "2025-11-13 17:15"]


def test_journalier_rh_avec_nuit(tmp_path):
    c = xlsx(tmp_path / "rh.xlsx", [["Rapport de présence"], [], ["Matricule", "Nom", "Service", "Date", "Heure d'entrée", "Heure de sortie"],
                                     ["M1", "Ali Ba", "Garage", "03/11/2025", "08:02", "17:01"],
                                     ["M2", "Ibou Ka", "Garage", "03/11/2025", "22:00", "06:05"],
                                     ["M3", "Sans Sortie", "Garage", "03/11/2025", "08:30", "-"]])
    ok, _ = lire(c)
    assert heures(ok, "M1") == ["2025-11-03 08:02", "2025-11-03 17:01"]
    assert heures(ok, "M2") == ["2025-11-03 22:00", "2025-11-04 06:05"]
    assert heures(ok, "M3") == ["2025-11-03 08:30"]


def test_journalier_plusieurs_paires(tmp_path):
    c = xlsx(tmp_path / "paires.xlsx", [["Emp No", "Name", "Date", "IN1", "OUT1", "IN2", "OUT2"],
                                         ["5", "Awa", "2025-11-03", "08:00", "12:30", "13:30", "17:00"]])
    ok, _ = lire(c)
    assert heures(ok, "5") == ["2025-11-03 08:00", "2025-11-03 12:30", "2025-11-03 13:30", "2025-11-03 17:00"]


def test_journalier_cellule_multiple(tmp_path):
    c = xlsx(tmp_path / "cellule.xlsx", [["User ID", "Name", "Date", "Punch Records"], ["9", "Bob", "2025-11-03", "08:01 12:30 13:31 17:05"]])
    ok, _ = lire(c)
    assert len(heures(ok, "9")) == 4


def test_matrice_mensuelle(tmp_path):
    entete = ["No", "Name"] + list(range(1, 31))
    l1 = ["101", "Awa Lo"] + [""] * 30
    l1[2 + 2], l1[2 + 3] = "08:01\n17:05", "07:55 16:58"
    c = xlsx(tmp_path / "matrice.xlsx", [["Attendance Record Report"], ["Période : 2025-11-01 ~ 2025-11-30"], entete, l1])
    corr = imp.analyser(c)
    assert corr.format == "matrice" and corr.mois_reference == "11/2025"
    ok, _ = lire(c)
    assert heures(ok, "101") == ["2025-11-03 08:01", "2025-11-03 17:05", "2025-11-04 07:55", "2025-11-04 16:58"]


def test_sans_entete_csv(tmp_path):
    c = texte(tmp_path / "brut.txt", "101,2025-11-03 08:01:00,0\n101,2025-11-03 17:00:00,1\n102,2025-11-03 09:00:00,0\n")
    ok, _ = lire(c)
    assert len(ok) == 3


def test_modele_enregistre(tmp_path, monkeypatch):
    monkeypatch.setattr(imp, "DOSSIER_MODELES", tmp_path / "modeles")
    c = xlsx(tmp_path / "bizarre.xlsx", [["Colonne A", "Colonne B", "Colonne C"], ["X1", "Awa", "2025-11-03 08:00"], ["X1", "Awa", "2025-11-03 17:00"]])
    corr = imp.analyser(c)
    assert corr is None or corr.confiance < 0.6
    with pytest.raises(imp.ImportImpossible):
        lecture.lire_pointages([c])
    manuel = imp.Correspondance(format="passages", feuille="Sheet", ligne_entete=0, colonnes={"id": 0, "nom": 1, "horodatage": 2},
                                signature=imp.signature(imp.charger(c)["Sheet"], 0))
    imp.enregistrer_modele("Format bizarre", manuel)
    imp._cache.clear()
    corr2 = imp.analyser(c)
    assert corr2.modele == "Format bizarre"
    ok, _ = lire(c)
    assert len(ok) == 2


def test_sens_utilise_pour_entree_sortie(tmp_path):
    c = xlsx(tmp_path / "sens.xlsx", [["ID", "Name", "Time", "Direction"],
                                       ["1", "A", "2025-11-03 07:50", "Entrée"], ["1", "A", "2025-11-03 12:00", "Entrée"],
                                       ["1", "A", "2025-11-03 17:05", "Sortie"], ["1", "A", "2025-11-03 17:30", "Entrée"]])
    ok, _ = lire(c)
    j = es.journalier(ok, Projet.charger(RACINE / "projets" / "DEMDIKK.json"))
    assert j["Entrée"].iloc[0] == "07:50" and j["Sortie"].iloc[0] == "17:05"

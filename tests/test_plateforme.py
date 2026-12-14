"""Parcours complet de Nieuwna (FastAPI) sur des données fictives."""
import os
import re
import sys
import tempfile
from pathlib import Path

DOSSIER = tempfile.mkdtemp(prefix="plateforme_test_")
os.environ["NIEUWNA_DONNEES"] = DOSSIER
os.environ["NIEUWNA_SANS_REPRISE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from serveur.app import app  # noqa: E402


def _csv():
    lignes = ["Person ID,Name,Department,Time,Attendance Check Point"]
    for ident, nom, srv in (("101", "Awa Lo", "Garage"), ("102", "Ali Ba", "Garage"), ("103", "Fatou Sow", "Bureau")):
        for j in range(2, 7):
            lignes.append(f"{ident},{nom},{srv},2026-11-0{j} 07:5{j},Porte")
            if not (ident == "103" and j == 4):  # une sortie manquante
                lignes.append(f"{ident},{nom},{srv},2026-11-0{j} 17:0{j},Porte")
    return "\n".join(lignes).encode()


def ok(r, texte=None):
    assert r.status_code < 400, (r.status_code, r.text[:2000])
    if texte:
        assert texte in r.text, texte
    return r


def test_parcours_complet():
    c = TestClient(app)
    assert "/premier-lancement" in str(c.get("/").url)
    ok(c.post("/premier-lancement", data=dict(login="admin", nom="A", mdp="motdepasse1", mdp2="motdepasse1",
                                                organisation="DEMDIKK", modele="Exemple_bureau.json")))
    ok(c.get("/horaires"), "Jour")
    ok(c.post("/imports", files=[("fichiers", ("pointages.csv", _csv()))]), "29 nouveaux")
    ok(c.get("/"), "Tableau de bord")
    # anomalie : sortie manquante de Fatou le 04/11, suggestion fondée sur ses habitudes
    r = ok(c.get("/anomalies"), "Fatou Sow")
    cle = re.search(r'name="cle" value="(103\|2026-11-04)"', r.text).group(1)
    ok(c.get("/anomalies/detail", params={"cle": cle}), "Sort d&#39;habitude")
    ok(c.post("/anomalies/pointage", data={"cle": cle, "heure": "17:04", "sens": "Sortie", "motif": "confirmé"}))
    r = ok(c.get("/anomalies"))
    assert "103|2026-11-04" not in r.text
    # suivi en groupe, férié, puis rapports
    ok(c.post("/agents/modifier", data={"groupe": "1", "sel": ["101", "102", "103"], "g_mode": "Suivi permanent"}))
    ok(c.get("/agents"), "Suivi permanent")
    ok(c.post("/feries", data={"date": "2026-11-06", "libelle": "Test"}))
    assert c.get("/paie").status_code == 404  # plus de module de paie
    from serveur import rapports_rh
    r = ok(c.get("/rapports"), "Rapports RH")
    for cle in rapports_rh.RAPPORTS:
        ok(c.get(f"/rapports/{cle}"), rapports_rh.RAPPORTS[cle]["titre"].replace("'", "&#39;"))
        e = c.get(f"/rapports/{cle}/excel")
        assert e.status_code == 200 and e.content[:2] == b"PK", cle
        pdf = c.get(f"/rapports/{cle}/pdf")
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF", cle
    ok(c.get("/rapports/presence_jour", params={"jour": "2026-11-04"}), "Fatou Sow")
    ok(c.get("/rapports/absents_jour", params={"jour": "2026-11-06"}), "Aucun absent")  # férié : personne n'est absent
    ok(c.get("/rapports/grille"), "Codes")
    ok(c.get("/rapports/corrections"), "Pointage saisi")
    pack = c.get("/rapports/pack.xlsx")
    assert pack.status_code == 200 and pack.content[:2] == b"PK"
    # congé, organisations, droits
    ok(c.post("/conges", data={"ident": "101", "du": "2026-11-02", "au": "2026-11-03", "type": "Mission", "motif": "Thiès"}))
    ok(c.get("/agents/101"), "Mission")
    ok(c.get("/rapports/conflits"), "Pointé pendant : Mission")
    ok(c.post("/organisations", data={"nom": "ELOF", "modele": ""}))
    ok(c.get("/"), "ELOF")
    ok(c.post("/utilisateurs", data={"login": "lecteur", "nom": "L", "role": "lecture", "mdp": "motdepasse2", "toutes": "1", "actif": "1"}))
    c2 = TestClient(app)
    ok(c2.post("/connexion", data={"login": "lecteur", "mdp": "motdepasse2", "suite": "/"}))
    ok(c2.get("/rapports"), "Rapports RH")  # la consultation voit les rapports
    r = c2.get("/agents/modifier")
    assert c2.post("/agents/modifier", data={"groupe": "1", "sel": ["101"], "g_mode": "Suivi permanent"}).url.path == "/"
    assert c2.post("/connexion", data={"login": "lecteur", "mdp": "faux", "suite": "/"}).status_code == 401
    for p in ("/analyse?lancer=1", "/calendrier", "/journal", "/sauvegardes", "/parametres", "/compte"):
        ok(c.get(p))


def _image(couleur):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 900), couleur).save(b, "PNG")
    return b.getvalue()


def test_photos():
    import io
    import zipfile
    c = TestClient(app)
    ok(c.post("/connexion", data={"login": "admin", "mdp": "motdepasse1", "suite": "/"}))
    ok(c.get("/org/1"))
    # une photo sur la fiche
    ok(c.post("/agents/101/photo", files={"fichier": ("awa.png", _image("red"))}))
    r = c.get("/photos/101")
    assert r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff"
    ok(c.get("/agents/101"), "/photos/101")
    # en lot : un zip nommé par matricule et par nom, plus un fichier inconnu
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("photos/102.png", _image("blue"))
        f.writestr("Fatou Sow.jpg", _image("green"))
        f.writestr("inconnu.png", _image("gray"))
    r = ok(c.post("/agents/photos", files=[("fichiers", ("photos.zip", z.getvalue()))]), "2 photo(s)")
    assert "inconnu.png" in r.text
    assert c.get("/photos/102").status_code == 200 and c.get("/photos/103").status_code == 200
    ok(c.get("/agents"), 'src="/photos/103"')
    # refus d'un fichier qui n'est pas une image, puis suppression
    ok(c.post("/agents/101/photo", files={"fichier": ("x.png", b"pas une image")}), "pas une image lisible")
    ok(c.post("/agents/101/photo/supprimer"))
    assert c.get("/photos/101").status_code == 404


def test_indicateurs_et_fiches_pdf():
    c = TestClient(app)
    ok(c.post("/connexion", data={"login": "admin", "mdp": "motdepasse1", "suite": "/"}))
    ok(c.get("/org/1"))
    r = ok(c.get("/indicateurs?n=3"), "Taux d'absentéisme")
    assert "Classement des départements" in r.text
    e = c.get("/indicateurs/export?n=3")
    assert e.content[:2] == b"PK"
    p = c.get("/agents/103/fiche.pdf")
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    p = c.get("/presences/fiches.pdf")
    assert p.status_code == 200 and p.content[:4] == b"%PDF" and p.content.count(b"/Type /Page\n") + p.content.count(b"/Type /Page ") >= 1


def test_bradford():
    import datetime as dt

    import pandas as pd

    from serveur import indicateurs
    jours = [dt.date(2026, 11, j) for j in (2, 3, 4, 5, 6, 9, 10)]
    st = ["Absent", "À l'heure", "Absent", "Absent", "À l'heure", "Absence justifiée", "Absent"]  # 3 épisodes, 4 jours
    d = pd.DataFrame({"ID": "1", "Nom": "A", "Service": "S", "_date": jours, "Statut": st, "_retard": 0, "_trav": 480.0, "_dshift": 480.0})
    t = indicateurs.par_agent(d, 30, 15)
    r = t.iloc[0]
    assert r["Épisodes d'absence"] == 3 and r["Jours d'absence"] == 4 and r["Indice de Bradford"] == 36
    assert r["Jours dus"] == 6 and r["Taux d'absentéisme %"] == round(400 / 6, 1)

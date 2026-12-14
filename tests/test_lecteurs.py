"""Lecteurs connectés : connecteurs testés contre de faux serveurs (Hik-Connect, ISAPI, BioStar 2, CrossChex), ADMS et dossier.

Le scénario tourne dans son propre processus (base de données vierge, indépendante des autres tests)."""
import datetime as dt
import subprocess
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def test_lecteurs_bout_en_bout():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-6000:]


if __name__ != "__main__":
    import pytest  # noqa: F401  (rien d'autre à importer côté pytest)
else:
    DOSSIER = tempfile.mkdtemp(prefix="lecteurs_test_")
    os.environ["NIEUWNA_DONNEES"] = DOSSIER
    os.environ["NIEUWNA_SANS_REPRISE"] = "1"
    os.environ["NIEUWNA_SANS_PLANIFICATEUR"] = "1"
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from fastapi.testclient import TestClient  # noqa: E402

    from serveur import base, lecteurs  # noqa: E402
    from serveur.app import app  # noqa: E402

AUJ = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)  # Africa/Dakar = UTC
H1 = (AUJ - dt.timedelta(hours=3)).replace(microsecond=0)
H2 = (AUJ - dt.timedelta(hours=2)).replace(microsecond=0)


class Faux(BaseHTTPRequestHandler):
    recu: list = []

    def log_message(self, *a):
        pass

    def _json(self, d, entetes=None):
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        for k, v in (entetes or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):  # noqa: N802
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Faux.recu.append((self.path, corps))
        p = self.path
        if p.endswith("/token/get"):
            ok = corps.get("secretKey") == "SECRET-OK-42"
            return self._json({"errorCode": "0", "data": {"accessToken": "hcc.x", "areaDomain": f"http://127.0.0.1:{self.server.server_port}"}}
                              if ok else {"errorCode": "OPEN000006", "message": "invalid key"})
        if p.endswith("/certificaterecords/search"):
            assert self.headers["Token"] == "hcc.x"
            if "beginTime" not in corps:                       # seule la variante « à plat » est acceptée
                return self._json({"errorCode": "OPEN000001", "message": "param error"})
            if corps["pageIndex"] > 1:
                return self._json({"errorCode": "0", "data": {"totalCount": 2, "recordList": []}})
            return self._json({"errorCode": "0", "data": {"totalCount": 2, "recordList": [
                {"personInfo": {"baseInfo": {"personCode": "101", "firstName": "Awa", "lastName": "Lo"}},
                 "occurTime": H1.replace(tzinfo=dt.timezone.utc).isoformat(), "deviceName": "POINTAGE LECLERC", "doorName": "Porte 1"},
                {"personInfo": {"baseInfo": {"personCode": "102", "firstName": "Ali", "lastName": "Ba"}},
                 "occurTime": H2.replace(tzinfo=dt.timezone.utc).isoformat(), "deviceName": "POINTAGE OUAKAM L7", "doorName": "Porte 1"}]}})
        if p.startswith("/ISAPI/AccessControl/AcsEvent"):
            pos = corps["AcsEventCond"]["searchResultPosition"]
            infos = [{"major": 5, "minor": 75, "time": H1.isoformat() + "+00:00", "employeeNoString": "201", "name": "Fatou Sow",
                      "cardReaderNo": 1, "attendanceStatus": "checkIn"},
                     {"major": 5, "minor": 76, "time": H1.isoformat() + "+00:00", "employeeNoString": ""}]
            return self._json({"AcsEvent": {"responseStatusStrg": "MORE" if pos == 0 else "OK",
                                             "InfoList": infos if pos == 0 else [{"major": 5, "minor": 75, "time": H2.isoformat() + "+00:00",
                                                                                   "employeeNoString": "201", "name": "Fatou Sow",
                                                                                   "attendanceStatus": "checkOut"}]}})
        if p == "/api/login":
            return self._json({"User": {}}, {"bs-session-id": "sess1"})
        if p == "/api/events/search":
            return self._json({"EventCollection": {"rows": [
                {"datetime": H1.strftime("%Y-%m-%dT%H:%M:%S.00Z"), "user_id": {"user_id": "301", "name": "Moussa"},
                 "device_id": {"name": "BioStation"}, "event_type_id": {"code": "4867"}},
                {"datetime": H2.strftime("%Y-%m-%dT%H:%M:%S.00Z"), "user_id": {"user_id": "301", "name": "Moussa"},
                 "device_id": {"name": "BioStation"}, "event_type_id": {"code": "5124"}}]}})   # échec -> ignoré
        if p == "/":
            if corps["header"]["nameSpace"] == "authorize.token":
                return self._json({"payload": {"token": "t1"}})
            return self._json({"payload": {"pageCount": 1, "list": [
                {"employee": {"workno": "401", "first_name": "Binta", "last_name": "Diallo"},
                 "checktime": H1.isoformat() + "+00:00", "device": {"name": "Anviz W2"}, "checktype": 0}]}})
        self.send_response(404)
        self.end_headers()


def _serveur():
    s = HTTPServer(("127.0.0.1", 0), Faux)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


def _connexion():
    c = TestClient(app)
    c.post("/premier-lancement", data=dict(login="admin", nom="A", mdp="motdepasse1", mdp2="motdepasse1",
                                          organisation="DEMDIKK", modele="Exemple_bureau.json"))
    return c


def _ids():
    with base.cx() as c:
        return {r[0] for r in c.execute("SELECT DISTINCT id FROM pointages")}


def scenario():
    srv, url = _serveur()
    c = _connexion()
    assert "Lecteurs connectés" in c.get("/lecteurs").text

    # Hik-Connect : mauvaise clé puis bonne clé, variante de requête apprise
    r = c.post("/lecteurs", data={"type": "hikconnect", "nom": "Hik-Connect DEMDIKK", "actif": "1", "heures": "13h, 21:00",
                                  "c_hikconnect__app_key": "ak", "c_hikconnect__secret_key": "mauvais", "c_hikconnect__serveur": url})
    assert r.status_code == 200
    hc = lecteurs.lister(1)[0]
    assert hc["heures"] == "13:00, 21:00" and hc["a_secrets"] == ["secret_key"]
    with base.cx() as cx:
        assert "mauvais" not in cx.execute("SELECT secrets FROM lecteurs").fetchone()[0]   # chiffré
    assert "Connexion Hik-Connect impossible" in c.post(f"/lecteurs/{hc['num']}/tester").text
    c.post("/lecteurs", data={"num": hc["num"], "type": "hikconnect", "nom": "Hik-Connect DEMDIKK", "actif": "1", "heures": "13:00",
                              "c_hikconnect__app_key": "ak", "c_hikconnect__secret_key": "SECRET-OK-42", "c_hikconnect__serveur": url})
    t = c.post(f"/lecteurs/{hc['num']}/tester").text
    assert "2 pointage(s) trouvé(s)" in t and "personCode" in t
    assert _ids() == set()                                   # un test n'enregistre rien
    assert "2 nouveau(x)" in c.post(f"/lecteurs/{hc['num']}/synchroniser").text
    assert {"101", "102"} <= _ids()
    assert lecteurs.obtenir(hc["num"])["config"]["variante"] == 0
    assert "0 nouveau(x)" in c.post(f"/lecteurs/{hc['num']}/synchroniser").text   # doublons ignorés
    with base.cx() as cx:
        assert cx.execute("SELECT nom FROM agents WHERE id='101'").fetchone()[0] == "Awa Lo"
        assert cx.execute("SELECT terminal FROM pointages WHERE id='102'").fetchone()[0] == "POINTAGE OUAKAM L7"

    # ISAPI direct (pagination MORE/OK, événement sans agent ignoré)
    host, port = url.split("//")[1].split(":")
    c.post("/lecteurs", data={"type": "hik_isapi", "nom": "Palais 1", "actif": "1", "c_hik_isapi__hote": host,
                              "c_hik_isapi__port": port, "c_hik_isapi__utilisateur": "admin", "c_hik_isapi__mot_de_passe": "x"})
    isapi = next(l for l in lecteurs.lister(1) if l["type"] == "hik_isapi")
    r = lecteurs.synchroniser(isapi["num"])
    assert r["ok"] and r["nouveaux"] == 2, r
    with base.cx() as cx:
        assert {x[0] for x in cx.execute("SELECT sens FROM pointages WHERE id='201'")} == {"Entrée", "Sortie"}

    # BioStar 2 (échec d'authentification ignoré) et CrossChex
    c.post("/lecteurs", data={"type": "biostar2", "nom": "Suprema", "actif": "1", "c_biostar2__url": url,
                              "c_biostar2__utilisateur": "admin", "c_biostar2__mot_de_passe": "x"})
    c.post("/lecteurs", data={"type": "crosschex", "nom": "Anviz", "actif": "1", "c_crosschex__url": url,
                              "c_crosschex__api_key": "k", "c_crosschex__api_secret": "s"})
    for l in lecteurs.lister(1):
        if l["type"] in ("biostar2", "crosschex"):
            assert lecteurs.synchroniser(l["num"])["nouveaux"] == 1, l["type"]
    assert {"301", "401"} <= _ids()

    # ADMS : pointeuse inconnue ignorée, puis pointeuse déclarée
    assert c.get("/iclock/cdata", params={"SN": "ABC123", "options": "all"}).text == "OK"
    c.post("/lecteurs", data={"type": "zk_adms", "nom": "ZK atelier", "actif": "1", "c_zk_adms__sn": "ABC123"})
    assert "GET OPTION FROM: ABC123" in c.get("/iclock/cdata", params={"SN": "ABC123"}).text
    lignes = f"501\t{H1:%Y-%m-%d %H:%M:%S}\t0\t1\t0\n501\t{H2:%Y-%m-%d %H:%M:%S}\t1\t1\t0\n"
    assert c.post("/iclock/cdata?SN=ABC123&table=ATTLOG&Stamp=1", content=lignes).text == "OK: 2"
    c.post("/iclock/cdata?SN=ABC123&table=OPERLOG", content="USER PIN=501\tName=Ndeye Fall\tPri=0\n")
    with base.cx() as cx:
        assert cx.execute("SELECT nom FROM agents WHERE id='501'").fetchone()[0] == "Ndeye Fall"
    assert c.get("/iclock/getrequest", params={"SN": "ABC123"}).text == "OK"

    # Dossier d'exports
    depot = Path(DOSSIER) / "depot"
    depot.mkdir()
    (depot / "export.csv").write_text("Person ID,Name,Department,Time,Attendance Check Point\n"
                                      f"601,Omar Diop,Garage,{H1:%Y-%m-%d %H:%M:%S},Porte\n", encoding="utf-8")
    c.post("/lecteurs", data={"type": "dossier", "nom": "Dépôt", "actif": "1", "c_dossier__chemin": str(depot)})
    d = next(l for l in lecteurs.lister(1) if l["type"] == "dossier")
    assert lecteurs.synchroniser(d["num"])["nouveaux"] == 1
    assert not (depot / "export.csv").exists() and list((depot / "traites").iterdir())

    # Page, planification, suppression
    page = c.get("/lecteurs").text
    assert "Hik-Connect DEMDIKK" in page and "Temps réel" in page and "SECRET-OK-42" not in page
    lec = lecteurs.obtenir(hc["num"])
    assert not lecteurs.a_faire(lec, dt.datetime.fromisoformat(lec["depuis"]) + dt.timedelta(minutes=1))
    assert lecteurs.a_faire({**lec, "depuis": "", "dernier": ""}, AUJ.replace(hour=13, minute=5))
    assert not lecteurs.a_faire({**lec, "depuis": "", "dernier": ""}, AUJ.replace(hour=12, minute=59))
    c.post(f"/lecteurs/{hc['num']}/supprimer")
    assert lecteurs.obtenir(hc["num"]) is None and {"101", "102"} <= _ids()
    srv.shutdown()


if __name__ == "__main__":
    scenario()
    print("scénario OK")

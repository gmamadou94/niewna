"""Lecture directe des pointeuses : Nieuwna va chercher les pointages lui-même.

Connecteurs :
  hikconnect  Hik-Connect for Teams (cloud Hikvision, OpenAPI AK/SK)  -> tous les terminaux de l'équipe
  hik_isapi   Terminal Hikvision joignable en réseau (ISAPI, compte admin du terminal)
  zkteco      Pointeuse ZKTeco joignable en réseau (port 4370, protocole pyzk)
  zk_adms     Pointeuse ZKTeco / compatible « ADMS / Push » qui envoie elle-même ses pointages à Nieuwna
  biostar2    Serveur Suprema BioStar 2 (API REST)
  crosschex   Anviz CrossChex Cloud (API cloud)
  dossier     Dossier où arrivent des exports (toute marque) : chaque nouveau fichier est importé

Chaque connecteur renvoie des lignes {id, nom, service, quand, terminal, lecteur, resultat, sens}.
Les doublons sont ignorés par la base (clé org + agent + horodatage + terminal).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import shutil
import ssl
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import base

FUSEAU_DEFAUT = "Africa/Dakar"
JOURS_INITIAUX = 7          # premier passage : on remonte d'une semaine
RECOUVREMENT_MIN = 60       # chaque passage relit la dernière heure (pointages arrivés en retard dans le cloud)
HEURES_DEFAUT = "13:00, 21:00"

# --------------------------------------------------------------------------- catalogue
# champ = (clé, libellé, genre, défaut, aide) ; genre « secret » = chiffré en base, jamais réaffiché
TYPES: dict[str, dict] = {
    "hikconnect": {
        "nom": "Hik-Connect for Teams (cloud Hikvision)",
        "aide": "Toutes les pointeuses Hikvision de l'équipe, sans rien installer sur les sites. Clés à créer dans "
                "Hik-Connect › Team › API Integration (AppKey / SecretKey).",
        "champs": [
            ("app_key", "AppKey (AK)", "texte", "", ""),
            ("secret_key", "SecretKey (SK)", "secret", "", ""),
            ("serveur", "Serveur", "choix:auto=Automatique|https://ieu.hikcentralconnect.com=Europe / Afrique (ieu)|"
                                   "https://isgp.hikcentralconnect.com=Asie / Afrique (isgp)|https://ius.hikcentralconnect.com=Amériques (ius)",
             "auto", "Laissez « Automatique » : le bon serveur est trouvé à la première connexion."),
            ("terminaux", "Limiter à ces terminaux (facultatif)", "texte", "", "Noms ou numéros de série séparés par des virgules ; vide = tous."),
        ],
    },
    "hik_isapi": {
        "nom": "Terminal Hikvision en réseau (ISAPI)",
        "aide": "Terminal MinMoe / DS-K1T joignable depuis le serveur (même réseau, VPN ou Tailscale sur le site).",
        "champs": [
            ("hote", "Adresse IP ou nom", "texte", "", "Ex. 192.168.1.200"),
            ("port", "Port", "texte", "80", "80 (http) ou 443 (https)"),
            ("utilisateur", "Utilisateur", "texte", "admin", ""),
            ("mot_de_passe", "Mot de passe du terminal", "secret", "", ""),
        ],
    },
    "zkteco": {
        "nom": "ZKTeco en réseau (port 4370)",
        "aide": "Pointeuse ZKTeco joignable depuis le serveur. Nieuwna lit sa mémoire de pointages sans rien effacer.",
        "champs": [
            ("hote", "Adresse IP", "texte", "", ""),
            ("port", "Port", "texte", "4370", ""),
            ("cle", "Clé de communication (Comm Key)", "secret", "", "0 ou vide si aucune"),
        ],
    },
    "zk_adms": {
        "nom": "ZKTeco / compatible ADMS (la pointeuse envoie)",
        "aide": "Dans la pointeuse : Menu › Communication › Cloud Server (ADMS) : adresse du serveur Nieuwna, port 80. "
                "Les pointages arrivent tout seuls, en temps réel.",
        "champs": [
            ("sn", "Numéro de série de la pointeuse", "texte", "", "Visible dans Menu › Infos système › Appareil"),
        ],
    },
    "biostar2": {
        "nom": "Suprema BioStar 2 (serveur)",
        "aide": "Lit les événements d'authentification réussie de toutes les pointeuses Suprema du serveur BioStar 2.",
        "champs": [
            ("url", "Adresse du serveur BioStar 2", "texte", "https://", "Ex. https://192.168.1.10"),
            ("utilisateur", "Identifiant", "texte", "admin", ""),
            ("mot_de_passe", "Mot de passe", "secret", "", ""),
            ("certificat", "Certificat du serveur", "choix:non=Ne pas vérifier (certificat auto-signé)|oui=Vérifier", "non", ""),
        ],
    },
    "crosschex": {
        "nom": "Anviz CrossChex Cloud",
        "aide": "Clés API dans CrossChex Cloud › Paramètres › API.",
        "champs": [
            ("url", "Adresse de l'API", "texte", "https://api.us.crosschexcloud.com/", "Selon la région du compte CrossChex"),
            ("api_key", "API Key", "texte", "", ""),
            ("api_secret", "API Secret", "secret", "", ""),
        ],
    },
    "dossier": {
        "nom": "Dossier d'exports (toute marque)",
        "aide": "Chaque nouveau fichier (Excel, CSV, TXT…) déposé dans ce dossier du serveur est importé puis rangé dans « traites ». "
                "Le format est reconnu comme dans « Pointages et imports ».",
        "champs": [
            ("chemin", "Dossier sur le serveur", "texte", "/opt/nieuwna/donnees/depot", ""),
        ],
    },
}


class ErreurLecteur(Exception):
    """Erreur compréhensible par la RH (affichée telle quelle)."""


# --------------------------------------------------------------------------- stockage
TABLE = """CREATE TABLE IF NOT EXISTS lecteurs (num INTEGER PRIMARY KEY AUTOINCREMENT, org INTEGER, nom TEXT, type TEXT,
    config TEXT DEFAULT '{}', secrets TEXT DEFAULT '', actif INTEGER DEFAULT 1, heures TEXT DEFAULT '', depuis TEXT DEFAULT '',
    dernier TEXT DEFAULT '', statut TEXT DEFAULT '', message TEXT DEFAULT '', total INTEGER DEFAULT 0)"""


def _c():
    c = base.cx()
    c.execute(TABLE)
    return c


def _fernet():
    from cryptography.fernet import Fernet
    cle = hashlib.sha256(("nieuwna-lecteurs:" + base.secret()).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(cle))


def _chiffrer(d: dict) -> str:
    return _fernet().encrypt(json.dumps(d).encode()).decode() if d else ""


def _dechiffrer(s: str) -> dict:
    if not s:
        return {}
    try:
        return json.loads(_fernet().decrypt(s.encode()))
    except Exception:  # noqa: BLE001
        return {}


def _ligne(r) -> dict:
    d = dict(r)
    d["config"] = json.loads(d.get("config") or "{}")
    d["a_secrets"] = sorted(_dechiffrer(d.pop("secrets", "")).keys())
    d["type_nom"] = TYPES.get(d["type"], {}).get("nom", d["type"])
    return d


def lister(org: int) -> list[dict]:
    with _c() as c:
        c.row_factory = __import__("sqlite3").Row
        return [_ligne(r) for r in c.execute("SELECT * FROM lecteurs WHERE org=? ORDER BY nom", (org,))]


def obtenir(num: int, org: int | None = None) -> dict | None:
    with _c() as c:
        c.row_factory = __import__("sqlite3").Row
        r = c.execute("SELECT * FROM lecteurs WHERE num=?" + (" AND org=?" if org is not None else ""),
                      (num,) if org is None else (num, org)).fetchone()
    return _ligne(r) if r else None


def _secrets(num: int) -> dict:
    with _c() as c:
        r = c.execute("SELECT secrets FROM lecteurs WHERE num=?", (num,)).fetchone()
    return _dechiffrer(r[0]) if r else {}


def enregistrer(org: int, num: int | None, nom: str, type_: str, valeurs: dict, actif: bool, heures: str) -> int:
    if type_ not in TYPES:
        raise ErreurLecteur("Type de lecteur inconnu.")
    if not nom.strip():
        raise ErreurLecteur("Donnez un nom au lecteur.")
    config, secrets = {}, (_secrets(num) if num else {})
    for cle, _lib, genre, defaut, _aide in TYPES[type_]["champs"]:
        v = str(valeurs.get(cle) or "").strip()
        if genre == "secret":
            if v:                      # vide = on garde l'ancien
                secrets[cle] = v
        else:
            config[cle] = v or defaut
    if type_ == "zk_adms" and not config.get("sn"):
        raise ErreurLecteur("Indiquez le numéro de série de la pointeuse.")
    heures = (", ".join(h for h in (_heure(x) for x in heures.split(",")) if h) or HEURES_DEFAUT) if type_ != "zk_adms" else ""
    with _c() as c:
        if num:
            c.execute("UPDATE lecteurs SET nom=?, type=?, config=?, secrets=?, actif=?, heures=? WHERE num=? AND org=?",
                      (nom.strip(), type_, json.dumps(config), _chiffrer(secrets), int(actif), heures, num, org))
        else:
            cur = c.execute("INSERT INTO lecteurs (org, nom, type, config, secrets, actif, heures) VALUES (?,?,?,?,?,?,?)",
                            (org, nom.strip(), type_, json.dumps(config), _chiffrer(secrets), int(actif), heures))
            num = cur.lastrowid
    return num


def supprimer(org: int, num: int) -> None:
    with _c() as c:
        c.execute("DELETE FROM lecteurs WHERE num=? AND org=?", (num, org))


def _heure(x: str) -> str:
    x = x.strip().replace("h", ":").replace("H", ":")
    try:
        h, m = (x.split(":") + ["0"])[:2]
        return f"{int(h):02d}:{int(m or 0):02d}" if 0 <= int(h) < 24 and 0 <= int(m or 0) < 60 else ""
    except ValueError:
        return ""


def _maj(num: int, **champs) -> None:
    with _c() as c:
        c.execute("UPDATE lecteurs SET " + ", ".join(f"{k}=?" for k in champs) + " WHERE num=?", (*champs.values(), num))


# --------------------------------------------------------------------------- outils HTTP
def _ssl(verifier: bool = True):
    if verifier:
        return ssl.create_default_context()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http(url: str, corps=None, entetes: dict | None = None, ouvreur=None, verifier=True, timeout=30):
    """POST JSON (ou GET si corps None). Retourne (json, entêtes)."""
    donnees = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(url, data=donnees, method="POST" if corps is not None else "GET",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **(entetes or {})})
    try:
        if ouvreur:
            r = ouvreur.open(req, timeout=timeout)
        else:
            r = urllib.request.urlopen(req, timeout=timeout, context=_ssl(verifier))  # noqa: S310
        with r:
            texte = r.read().decode("utf-8", "replace")
            return (json.loads(texte) if texte.strip() else {}), dict(r.headers)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code == 401:
            raise ErreurLecteur("Identifiants refusés (401) : vérifiez l'utilisateur et le mot de passe / les clés.") from e
        raise ErreurLecteur(f"Le serveur a répondu {e.code} : {detail}") from e
    except urllib.error.URLError as e:
        raise ErreurLecteur(f"Connexion impossible à {url.split('/')[2]} : {e.reason}. L'appareil est-il joignable depuis le serveur ?") from e
    except TimeoutError as e:
        raise ErreurLecteur(f"Pas de réponse de {url.split('/')[2]} (délai dépassé).") from e
    except json.JSONDecodeError as e:
        raise ErreurLecteur("Réponse inattendue (ce n'est pas du JSON) : l'adresse est-elle la bonne ?") from e


def _iso(d: dt.datetime, tz: ZoneInfo) -> str:
    return d.replace(tzinfo=tz).isoformat(timespec="seconds")


def _local(v, tz: ZoneInfo) -> dt.datetime | None:
    """Horodatage d'un appareil (ISO avec fuseau, epoch s/ms, texte) -> datetime local naïf."""
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            n = float(v)
            t = pd.Timestamp(n / 1000 if n > 1e11 else n, unit="s", tz="UTC")
        else:
            t = pd.Timestamp(str(v).replace("Z", "+00:00"))
        if t.tzinfo is not None:
            t = t.tz_convert(tz).tz_localize(None)
        return t.to_pydatetime().replace(microsecond=0)
    except (ValueError, TypeError):
        return None


def _aplatir(d, prefixe="") -> dict:
    """{'a': {'b': 1}} -> {'a.b': 1, 'b': 1} (clés en minuscules, la plus courte l'emporte)."""
    out: dict = {}
    if isinstance(d, dict):
        for k, v in d.items():
            cle = f"{prefixe}.{k}".lower().strip(".")
            if isinstance(v, (dict, list)) and not (isinstance(v, list) and v and not isinstance(v[0], dict)):
                for kk, vv in _aplatir(v if isinstance(v, dict) else (v[0] if v else {}), cle).items():
                    out.setdefault(kk, vv)
            else:
                out.setdefault(cle, v)
                out.setdefault(str(k).lower(), v)
    return out


def _premier(f: dict, noms: list[str]) -> str:
    for n in noms:
        v = f.get(n)
        if v not in (None, "", [], {}):
            return str(v).strip()
    for n in noms:  # clé imbriquée se terminant par ce nom
        for k, v in f.items():
            if k.endswith("." + n) and v not in (None, "", [], {}):
                return str(v).strip()
    return ""


def _liste(d) -> list[dict]:
    """Première liste d'objets trouvée dans une réponse (recordList, list, rows, InfoList…)."""
    if isinstance(d, list):
        return [x for x in d if isinstance(x, dict)]
    if isinstance(d, dict):
        for v in d.values():
            if isinstance(v, list) and (not v or isinstance(v[0], dict)):
                return [x for x in v if isinstance(x, dict)]
        for v in d.values():
            r = _liste(v) if isinstance(v, dict) else []
            if r:
                return r
    return []


_SORTIES = {"checkout", "check out", "check-out", "sortie", "out", "breakout", "break out", "overtimeout", "overtime out", "1", "5"}
_ENTREES = {"checkin", "check in", "check-in", "entree", "entrée", "in", "breakin", "break in", "overtimein", "overtime in", "0", "4"}


def _sens(v) -> str:
    s = str(v if v is not None else "").strip().lower().replace("_", " ")
    return "Sortie" if s in _SORTIES else "Entrée" if s in _ENTREES else ""


# --------------------------------------------------------------------------- connecteurs
def _hikconnect(cfg, sec, debut, fin, tz, echantillon=None):
    if not cfg.get("app_key") or not sec.get("secret_key"):
        raise ErreurLecteur("Renseignez l'AppKey et la SecretKey (Hik-Connect › Team › API Integration).")
    if cfg.get("serveur", "auto") != "auto":
        serveurs = [cfg["serveur"]]
    else:
        serveurs = [cfg.get("domaine_trouve", ""), "https://ieu.hikcentralconnect.com", "https://isgp.hikcentralconnect.com",
                    "https://ius.hikcentralconnect.com"]
    jeton, domaine, derniere = None, None, None
    for s in [x for i, x in enumerate(serveurs) if x and x not in serveurs[:i]]:
        try:
            r, _ = _http(s.rstrip("/") + "/api/hccgw/platform/v1/token/get", {"appKey": cfg["app_key"], "secretKey": sec["secret_key"]})
        except ErreurLecteur as e:
            derniere = str(e)
            continue
        if str(r.get("errorCode")) == "0" and r.get("data", {}).get("accessToken"):
            jeton = r["data"]["accessToken"]
            domaine = (r["data"].get("areaDomain") or s).rstrip("/")
            cfg["domaine_trouve"] = domaine
            break
        derniere = f"clés refusées ({r.get('errorCode')} {r.get('message', '')})".strip()
    if not jeton:
        raise ErreurLecteur(f"Connexion Hik-Connect impossible : {derniere}. Vérifiez l'AppKey / SecretKey.")
    url = domaine + "/api/hccgw/acs/v1/event/certificaterecords/search"
    filtre = [x.strip().lower() for x in (cfg.get("terminaux") or "").split(",") if x.strip()]
    variantes = [lambda p: {"pageIndex": p, "pageSize": 100, "beginTime": _iso(debut, tz), "endTime": _iso(fin, tz)},
                 lambda p: {"pageIndex": p, "pageSize": 100, "searchCriteria": {"beginTime": _iso(debut, tz), "endTime": _iso(fin, tz)}},
                 lambda p: {"pageIndex": p, "pageSize": 100, "startTime": _iso(debut, tz), "endTime": _iso(fin, tz)}]
    ordre = [int(cfg.get("variante", 0))] + [i for i in range(len(variantes)) if i != int(cfg.get("variante", 0))]
    lignes, erreur = [], None
    for v in ordre:
        lignes, page, ok = [], 1, False
        while page <= 500:
            r, _ = _http(url, variantes[v](page), {"Token": jeton})
            if str(r.get("errorCode", "0")) != "0":
                erreur = f"{r.get('errorCode')} {r.get('message', '')}".strip()
                break
            ok = True
            recs = _liste(r.get("data", r))
            if echantillon is not None and recs and not echantillon:
                echantillon.extend(recs[:3])
            for rec in recs:
                f = _aplatir(rec)
                terminal = _premier(f, ["devicename", "acsdevicename", "resourcename", "deviceserialno", "serialno"])
                if filtre and not any(x in terminal.lower() or x in json.dumps(rec).lower() for x in filtre):
                    continue
                prenom, nomf = _premier(f, ["firstname", "givenname"]), _premier(f, ["lastname", "familyname"])
                lignes.append({
                    "id": _premier(f, ["personcode", "employeeno", "employeenostring", "personno", "employeeid", "personid"]),
                    "nom": _premier(f, ["personname", "fullname", "name"]) or f"{prenom} {nomf}".strip(),
                    "service": _premier(f, ["orgname", "departmentname", "department", "groupname"]),
                    "quand": _local(_premier(f, ["occurtime", "eventtime", "recordtime", "swipetime", "devicetime", "time"]), tz),
                    "terminal": terminal, "lecteur": _premier(f, ["doorname", "elementname", "readername"]),
                    "resultat": "", "sens": _sens(_premier(f, ["attendancestatus", "checktype", "direction"])),
                })
            data = r.get("data") if isinstance(r.get("data"), dict) else {}
            total = data.get("totalCount") or data.get("total")
            if len(recs) < 100 or (total and page * 100 >= int(total)):
                break
            page += 1
        if ok:
            cfg["variante"] = v
            return lignes
    raise ErreurLecteur(f"Hik-Connect a refusé la recherche des pointages : {erreur}. "
                        "Vérifiez que le compte API a accès au contrôle d'accès.")


def _hik_isapi(cfg, sec, debut, fin, tz, echantillon=None):
    hote, port = cfg.get("hote"), str(cfg.get("port") or "80")
    if not hote:
        raise ErreurLecteur("Indiquez l'adresse du terminal.")
    url = f"{'https' if port == '443' else 'http'}://{hote}:{port}/ISAPI/AccessControl/AcsEvent?format=json"
    mdp = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    mdp.add_password(None, url, cfg.get("utilisateur") or "admin", sec.get("mot_de_passe", ""))
    ouvreur = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mdp), urllib.request.HTTPBasicAuthHandler(mdp),
                                          urllib.request.HTTPSHandler(context=_ssl(False)))
    lignes, pos, ident = [], 0, str(uuid.uuid4())
    for _ in range(2000):
        r, _ = _http(url, {"AcsEventCond": {"searchID": ident, "searchResultPosition": pos, "maxResults": 30, "major": 5, "minor": 0,
                                            "startTime": _iso(debut, tz), "endTime": _iso(fin, tz)}}, ouvreur=ouvreur)
        ev = r.get("AcsEvent", {})
        infos = ev.get("InfoList", []) or []
        if echantillon is not None and infos and not echantillon:
            echantillon.extend(infos[:3])
        for i in infos:
            ident_agent = str(i.get("employeeNoString") or i.get("employeeNo") or "").strip()
            if not ident_agent:
                continue
            lignes.append({"id": ident_agent, "nom": i.get("name", ""), "service": "", "quand": _local(i.get("time"), tz),
                           "terminal": cfg.get("_nom", hote), "lecteur": f"Lecteur {i.get('cardReaderNo')}" if i.get("cardReaderNo") else "",
                           "resultat": str(i.get("currentVerifyMode") or ""), "sens": _sens(i.get("attendanceStatus"))})
        pos += len(infos)
        if ev.get("responseStatusStrg") != "MORE" or not infos:
            break
    return lignes


def _zkteco(cfg, sec, debut, fin, tz, echantillon=None):
    try:
        from zk import ZK
    except ImportError as e:
        raise ErreurLecteur("Module ZKTeco absent sur le serveur : relancez le déploiement (pyzk).") from e
    if not cfg.get("hote"):
        raise ErreurLecteur("Indiquez l'adresse IP de la pointeuse.")
    cle = sec.get("cle") or "0"
    zk = ZK(cfg["hote"], port=int(cfg.get("port") or 4370), timeout=20, password=int(cle) if cle.isdigit() else 0, ommit_ping=True)
    try:
        conn = zk.connect()
    except Exception as e:  # noqa: BLE001
        raise ErreurLecteur(f"Connexion impossible à la pointeuse {cfg['hote']} : {e}") from e
    try:
        noms = {str(u.user_id): u.name for u in conn.get_users() or []}
        lignes = []
        for a in conn.get_attendance() or []:
            if debut <= a.timestamp <= fin:
                lignes.append({"id": str(a.user_id), "nom": noms.get(str(a.user_id), ""), "service": "", "quand": a.timestamp.replace(microsecond=0),
                               "terminal": cfg.get("_nom", cfg["hote"]), "lecteur": "", "resultat": "", "sens": _sens(a.punch)})
        if echantillon is not None:
            echantillon.extend({"user_id": x["id"], "timestamp": str(x["quand"])} for x in lignes[:3])
        return lignes
    finally:
        conn.disconnect()


def _biostar2(cfg, sec, debut, fin, tz, echantillon=None):
    url = (cfg.get("url") or "").rstrip("/")
    if not url.startswith("http"):
        raise ErreurLecteur("Indiquez l'adresse du serveur BioStar 2 (https://…).")
    verifier = cfg.get("certificat") == "oui"
    _, ent = _http(url + "/api/login", {"User": {"login_id": cfg.get("utilisateur"), "password": sec.get("mot_de_passe", "")}}, verifier=verifier)
    session = next((v for k, v in ent.items() if k.lower() == "bs-session-id"), None)
    if not session:
        raise ErreurLecteur("BioStar 2 n'a pas ouvert de session : identifiants à vérifier.")
    z = lambda d: d.replace(tzinfo=tz).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.00Z")  # noqa: E731
    lignes, decalage = [], 0
    while decalage < 1_000_000:
        r, _ = _http(url + "/api/events/search", {"Query": {"limit": 1000, "offset": decalage,
                     "conditions": [{"column": "datetime", "operator": 3, "values": [z(debut), z(fin)]}],
                     "orders": [{"column": "datetime", "descending": False}]}}, {"bs-session-id": session}, verifier=verifier)
        rows = r.get("EventCollection", {}).get("rows", []) or []
        if echantillon is not None and rows and not echantillon:
            echantillon.extend(rows[:3])
        for e in rows:
            u = e.get("user_id") or {}
            code = int(str((e.get("event_type_id") or {}).get("code") or 0) or 0)
            if not u.get("user_id") or code // 256 not in (0x10, 0x13):   # VERIFY_SUCCESS / IDENTIFY_SUCCESS
                continue
            lignes.append({"id": str(u["user_id"]), "nom": u.get("name", ""), "service": (e.get("user_group_id") or {}).get("name", ""),
                           "quand": _local(e.get("datetime"), tz), "terminal": (e.get("device_id") or {}).get("name", ""),
                           "lecteur": "", "resultat": "", "sens": _sens((e.get("tna_key") or ""))})
        if len(rows) < 1000:
            break
        decalage += 1000
    return lignes


def _crosschex(cfg, sec, debut, fin, tz, echantillon=None):
    url = (cfg.get("url") or "").rstrip("/") + "/"
    if not cfg.get("api_key") or not sec.get("api_secret"):
        raise ErreurLecteur("Renseignez l'API Key et l'API Secret de CrossChex Cloud.")
    ent = lambda ns, act: {"nameSpace": ns, "nameAction": act, "version": "1.0", "requestId": str(uuid.uuid4()),  # noqa: E731
                           "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    r, _ = _http(url, {"header": ent("authorize.token", "token"), "payload": {"api_key": cfg["api_key"], "api_secret": sec["api_secret"]}})
    jeton = (r.get("payload") or {}).get("token")
    if not jeton:
        raise ErreurLecteur(f"CrossChex a refusé les clés : {json.dumps(r)[:200]}")
    lignes, page = [], 1
    while page <= 1000:
        r, _ = _http(url, {"header": ent("attendance.record", "getrecord"), "authorize": {"type": "token", "token": jeton},
                           "payload": {"begin_time": _iso(debut, tz), "end_time": _iso(fin, tz), "order": "asc", "page": page, "per_page": 100}})
        p = r.get("payload") or {}
        recs = p.get("list", []) or []
        if echantillon is not None and recs and not echantillon:
            echantillon.extend(recs[:3])
        for x in recs:
            e = x.get("employee") or {}
            lignes.append({"id": str(e.get("workno") or "").strip(), "nom": f"{e.get('first_name', '')} {e.get('last_name', '')}".strip(),
                           "service": e.get("department", "") or "", "quand": _local(x.get("checktime"), tz),
                           "terminal": (x.get("device") or {}).get("name", ""), "lecteur": "", "resultat": "", "sens": _sens(x.get("checktype"))})
        if page >= int(p.get("pageCount") or 1):
            break
        page += 1
    return lignes


def _dossier(cfg, sec, debut, fin, tz, echantillon=None, org=None):
    from rapports import import_universel as imp
    from rapports import lecture
    d = Path(cfg.get("chemin") or "")
    if not d.is_dir():
        raise ErreurLecteur(f"Le dossier « {d} » n'existe pas sur le serveur.")
    faits = d / "traites"
    faits.mkdir(exist_ok=True)
    lignes, refus = [], []
    for f in sorted(p for p in d.iterdir() if p.is_file() and not p.name.startswith((".", "~"))):
        try:
            ok, _ko = lecture.lire_pointages([str(f)])
        except imp.ImportImpossible:
            refus.append(f.name)
            continue
        for r in ok.fillna("").itertuples(index=False):
            lignes.append({"id": r.ID, "nom": r.Nom, "service": r.Service, "quand": pd.Timestamp(r.Horodatage).to_pydatetime(),
                           "terminal": r.Terminal, "lecteur": r.Lecteur, "resultat": r.Resultat, "sens": r.Sens})
        shutil.move(str(f), faits / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{f.name}")
    if echantillon is not None:
        echantillon.extend({"id": x["id"], "quand": str(x["quand"])} for x in lignes[:3])
    if refus and not lignes:
        raise ErreurLecteur(f"Format non reconnu pour : {', '.join(refus)}. Importez-le une fois dans « Pointages et imports » "
                            "pour enregistrer le modèle de colonnes, puis relancez.")
    return lignes


CONNECTEURS = {"hikconnect": _hikconnect, "hik_isapi": _hik_isapi, "zkteco": _zkteco, "biostar2": _biostar2,
               "crosschex": _crosschex, "dossier": _dossier}


# --------------------------------------------------------------------------- synchronisation
_verrou = threading.Lock()


def fuseau() -> ZoneInfo:
    try:
        return ZoneInfo(base.param("fuseau") or FUSEAU_DEFAUT)
    except Exception:  # noqa: BLE001
        return ZoneInfo(FUSEAU_DEFAUT)


def enregistrer_lignes(org: int, nom_lecteur: str, lignes: list[dict]) -> tuple[int, int]:
    """Insère les pointages ; retourne (nouveaux pointages, nouveaux agents)."""
    lignes = [x for x in lignes if x.get("id") and x.get("quand")]
    if not lignes:
        return 0, 0
    df = pd.DataFrame([{"ID": str(x["id"]).strip(), "Nom": x.get("nom") or "", "Service": x.get("service") or "",
                        "Horodatage": pd.Timestamp(x["quand"]), "Terminal": x.get("terminal") or nom_lecteur,
                        "Lecteur": x.get("lecteur") or "", "Resultat": x.get("resultat") or "", "Sens": x.get("sens") or "",
                        "Fichier": f"Lecteur {nom_lecteur}"} for x in lignes])
    n = base.ajouter_pointages(org, df)
    na = base.ajouter_agents_inconnus(org, df, base.projet(org).horaire_defaut)
    return n, na


def synchroniser(num: int, qui: str = "automatique", test: bool = False) -> dict:
    """Va chercher les pointages d'un lecteur. test=True : lit sans enregistrer et renvoie un échantillon brut."""
    lec = obtenir(num)
    if not lec:
        raise ErreurLecteur("Lecteur introuvable.")
    if lec["type"] == "zk_adms":
        return {"ok": True, "message": "Cette pointeuse envoie ses pointages elle-même : rien à aller chercher.", "lus": 0, "nouveaux": 0}
    tz = fuseau()
    maintenant_local = dt.datetime.now(tz).replace(tzinfo=None, microsecond=0)
    if test:
        debut = maintenant_local - dt.timedelta(days=1)
    elif lec["depuis"]:
        debut = dt.datetime.fromisoformat(lec["depuis"]) - dt.timedelta(minutes=RECOUVREMENT_MIN)
    else:
        debut = maintenant_local - dt.timedelta(days=int(lec["config"].get("jours_initiaux") or JOURS_INITIAUX))
    cfg = {**lec["config"], "_nom": lec["nom"]}
    echantillon: list = []
    with _verrou:
        try:
            fn = CONNECTEURS[lec["type"]]
            lignes = fn(cfg, _secrets(num), debut, maintenant_local, tz, echantillon)
        except ErreurLecteur as e:
            if not test:
                _maj(num, dernier=maintenant_local.isoformat(sep=" "), statut="erreur", message=str(e)[:500])
            return {"ok": False, "message": str(e), "lus": 0, "nouveaux": 0, "echantillon": echantillon}
        except Exception as e:  # noqa: BLE001
            msg = f"Erreur inattendue : {type(e).__name__} {e}"[:500]
            if not test:
                _maj(num, dernier=maintenant_local.isoformat(sep=" "), statut="erreur", message=msg)
            return {"ok": False, "message": msg, "lus": 0, "nouveaux": 0, "echantillon": echantillon}
        # le connecteur a pu apprendre des réglages (domaine Hik-Connect, variante de requête)
        nouveaux_cfg = {k: v for k, v in cfg.items() if not k.startswith("_")}
        if nouveaux_cfg != lec["config"]:
            _maj(num, config=json.dumps(nouveaux_cfg))
        valides = [x for x in lignes if x.get("id") and x.get("quand")]
        if test:
            return {"ok": True, "lus": len(valides), "nouveaux": 0, "echantillon": echantillon[:3],
                    "message": f"Connexion réussie : {len(valides)} pointage(s) trouvé(s) sur les dernières 24 h (rien n'est enregistré pendant un test)."}
        n, na = enregistrer_lignes(lec["org"], lec["nom"], valides)
        msg = f"{len(valides)} pointage(s) lu(s), {n} nouveau(x)" + (f", {na} nouvel(aux) agent(s)" if na else "")
        _maj(num, depuis=maintenant_local.isoformat(), dernier=maintenant_local.isoformat(sep=" "), statut="ok", message=msg, total=lec["total"] + n)
        if n or na:
            base.tracer(qui, lec["org"], f"Lecteur {lec['nom']} : {msg}")
        return {"ok": True, "message": msg, "lus": len(valides), "nouveaux": n, "agents": na}


def a_faire(lec: dict, maintenant_local: dt.datetime) -> bool:
    """Un lecteur est dû si un de ses créneaux du jour est passé depuis son dernier passage."""
    if not lec["actif"] or lec["type"] == "zk_adms":
        return False
    vus = [dt.datetime.fromisoformat(x) for x in (lec["depuis"], lec["dernier"]) if x]
    dernier = max(vus) if vus else None   # dernier essai, réussi ou non : pas de relance en boucle sur une erreur
    for h in [x for x in (lec["heures"] or HEURES_DEFAUT).split(",") if _heure(x)]:
        hh, mm = map(int, _heure(h).split(":"))
        creneau = maintenant_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if creneau <= maintenant_local and (dernier is None or dernier < creneau):
            return True
    return False


def tous_les_lecteurs() -> list[dict]:
    with _c() as c:
        c.row_factory = __import__("sqlite3").Row
        return [_ligne(r) for r in c.execute("SELECT * FROM lecteurs")]


def tourner_une_fois() -> int:
    n = 0
    now = dt.datetime.now(fuseau()).replace(tzinfo=None)
    for lec in tous_les_lecteurs():
        if a_faire(lec, now):
            synchroniser(lec["num"])
            n += 1
    return n


def demarrer_planificateur(intervalle_s: int = 300) -> threading.Thread:
    def boucle():
        time.sleep(20)
        while True:
            try:
                tourner_une_fois()
            except Exception as e:  # noqa: BLE001
                base.tracer("système", None, f"Planificateur des lecteurs : {e}"[:300])
            time.sleep(intervalle_s)
    t = threading.Thread(target=boucle, name="lecteurs", daemon=True)
    t.start()
    return t


# --------------------------------------------------------------------------- ADMS (la pointeuse pousse)
def lecteur_adms(sn: str) -> dict | None:
    for lec in tous_les_lecteurs():
        if lec["type"] == "zk_adms" and lec["actif"] and lec["config"].get("sn", "").strip().upper() == sn.strip().upper():
            return lec
    return None


def options_adms(sn: str) -> str:
    return "\n".join([f"GET OPTION FROM: {sn}", "ATTLOGStamp=None", "OPERLOGStamp=9999", "ATTPHOTOStamp=None", "ErrorDelay=30",
                      "Delay=10", "TransTimes=00:00;14:05", "TransInterval=1", "TransFlag=TransData AttLog OpLog EnrollUser",
                      f"TimeZone={int(dt.datetime.now(fuseau()).utcoffset().total_seconds() // 3600)}", "Realtime=1", "Encrypt=None", ""])


def recevoir_adms(sn: str, table: str, texte: str) -> int:
    """Traite un envoi ADMS. ATTLOG : « PIN \\t AAAA-MM-JJ HH:MM:SS \\t état \\t mode … ». OPERLOG : noms des agents."""
    lec = lecteur_adms(sn)
    if not lec:
        base.definir("adms_inconnu", f"{sn} le {base.maintenant()}")
        return 0
    if table.upper() == "ATTLOG":
        lignes = []
        for l in texte.splitlines():
            p = l.strip().split("\t")
            if len(p) >= 2 and p[0].strip():
                quand = _local(p[1].strip(), fuseau())
                lignes.append({"id": p[0].strip(), "quand": quand, "terminal": lec["nom"],
                               "sens": _sens(p[2]) if len(p) > 2 else "", "resultat": ""})
        n, na = enregistrer_lignes(lec["org"], lec["nom"], lignes)
        msg = f"{len(lignes)} pointage(s) reçu(s), {n} nouveau(x)" + (f", {na} nouvel(aux) agent(s)" if na else "")
        _maj(lec["num"], dernier=base.maintenant(), statut="ok", message=msg, total=lec["total"] + n)
        return len(lignes)
    if table.upper() == "OPERLOG":
        noms = {}
        for l in texte.splitlines():
            if l.startswith("USER "):
                champs = dict(x.split("=", 1) for x in l[5:].split("\t") if "=" in x)
                if champs.get("PIN") and champs.get("Name"):
                    noms[champs["PIN"].strip()] = champs["Name"].strip()
        if noms:
            with base.cx() as c:
                c.executemany("UPDATE agents SET nom=? WHERE org=? AND id=? AND (nom='' OR nom='(Sans nom)')",
                              [(v, lec["org"], k) for k, v in noms.items()])
        _maj(lec["num"], dernier=base.maintenant())
        return len(noms)
    _maj(lec["num"], dernier=base.maintenant())
    return 0

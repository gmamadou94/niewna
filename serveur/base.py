"""Base de données de Nieuwna (SQLite, un fichier : donnees/nieuwna.db), multi-organisation."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import sqlite3
from pathlib import Path

import pandas as pd

import shutil

from rapports.presence import Regles, mode_normalise
from rapports.projet import Horaire, Projet, lister_projets

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = Path(os.environ.get("NIEUWNA_DONNEES", os.environ.get("PLATEFORME_DONNEES", RACINE / "donnees")))
CHEMIN = DOSSIER / "nieuwna.db"
# reprise automatique des données de l'ancienne plateforme « Paie & Pointage » (dossier voisin RapportsPointage)
PLATEFORME_PRECEDENTE = RACINE.parent / "RapportsPointage" / "donnees"
ANCIENNE = DOSSIER / "paie.db"

ROLES = {"admin": "Administrateur", "rh": "Ressources humaines", "chef": "Chef de site",
         "compta": "Gestionnaire (lecture et rapports)", "lecture": "Consultation"}
# types d'absence justifiée (le booléen n'est plus utilisé : conservé pour compatibilité de la base)
TYPES_CONGES = {t: True for t in (
    "Congé annuel", "Maladie", "Accident du travail", "Maternité / paternité", "Mission", "Formation", "Permission",
    "Récupération", "Télétravail", "Repos compensateur", "Évènement familial", "Absence autorisée", "Grève",
    "Mise à pied / suspension", "Autre absence justifiée")}

SCHEMA = """
CREATE TABLE IF NOT EXISTS organisations (id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT UNIQUE, cree TEXT,
    regles TEXT DEFAULT '{}', reglages TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS utilisateurs (login TEXT PRIMARY KEY, nom TEXT, role TEXT, sel TEXT, hash TEXT, actif INTEGER DEFAULT 1,
    cree TEXT, orgs TEXT DEFAULT '*');
CREATE TABLE IF NOT EXISTS agents (org INTEGER, id TEXT, nom TEXT, service TEXT, mode TEXT DEFAULT 'Suivi si pointages', taux REAL DEFAULT 0,
    horaire TEXT DEFAULT '', jours TEXT DEFAULT 'Lun-Ven', actif INTEGER DEFAULT 1, maj TEXT, PRIMARY KEY (org, id));
CREATE TABLE IF NOT EXISTS pointages (org INTEGER, id TEXT, nom TEXT, service TEXT, horodatage TEXT, terminal TEXT, lecteur TEXT,
    resultat TEXT, sens TEXT, fichier TEXT, UNIQUE (org, id, horodatage, terminal));
CREATE INDEX IF NOT EXISTS ix_p_org_date ON pointages (org, horodatage);
CREATE TABLE IF NOT EXISTS horaires (org INTEGER, nom TEXT, debut TEXT, fin TEXT, service TEXT DEFAULT '', entree_de TEXT DEFAULT '',
    entree_a TEXT DEFAULT '', sortie_de TEXT DEFAULT '', sortie_a TEXT DEFAULT '', PRIMARY KEY (org, nom));
CREATE TABLE IF NOT EXISTS feries (org INTEGER, date TEXT, libelle TEXT, PRIMARY KEY (org, date));
CREATE TABLE IF NOT EXISTS conges (num INTEGER PRIMARY KEY AUTOINCREMENT, org INTEGER, id TEXT, du TEXT, au TEXT, type TEXT,
    paye INTEGER, motif TEXT, par TEXT, le TEXT);
CREATE TABLE IF NOT EXISTS validations (org INTEGER, id TEXT, date TEXT, payer INTEGER, motif TEXT, par TEXT, le TEXT,
    PRIMARY KEY (org, id, date));
CREATE TABLE IF NOT EXISTS periodes (org INTEGER, cle TEXT, debut TEXT, fin TEXT, statut TEXT, par_rh TEXT, le_rh TEXT,
    par_compta TEXT, le_compta TEXT, total REAL, PRIMARY KEY (org, cle));
CREATE TABLE IF NOT EXISTS paie_lignes (org INTEGER, periode TEXT, id TEXT, ligne TEXT, PRIMARY KEY (org, periode, id));
CREATE TABLE IF NOT EXISTS parametres (cle TEXT PRIMARY KEY, valeur TEXT);
CREATE TABLE IF NOT EXISTS journal (le TEXT, qui TEXT, org INTEGER, action TEXT);
"""


def _reprendre_plateforme_precedente() -> None:
    """Au premier lancement, copie la base et les photos de l'ancienne plateforme si elle est à côté."""
    ancienne = PLATEFORME_PRECEDENTE / "plateforme.db"
    if CHEMIN.exists() or not ancienne.exists() or os.environ.get("NIEUWNA_SANS_REPRISE"):
        return
    src = sqlite3.connect(ancienne)
    dst = sqlite3.connect(CHEMIN)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    photos = PLATEFORME_PRECEDENTE / "photos"
    if photos.is_dir() and not (DOSSIER / "photos").exists():
        shutil.copytree(photos, DOSSIER / "photos")


class _Connexion(sqlite3.Connection):
    """`with cx() as c:` valide (ou annule) puis FERME la connexion.
    sqlite3.Connection seule ne ferme rien en sortie de bloc : chaque requête laissait 1 descripteur ouvert,
    jusqu'à « Too many open files » (limite 1 024) et l'arrêt du service."""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def cx() -> sqlite3.Connection:
    DOSSIER.mkdir(parents=True, exist_ok=True)
    _reprendre_plateforme_precedente()
    c = sqlite3.connect(CHEMIN, timeout=30, factory=_Connexion)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    return c


def maintenant() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _lignes(sql: str, params=()) -> list[dict]:
    with cx() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _df(sql: str, params=()) -> pd.DataFrame:
    with cx() as c:
        return pd.read_sql(sql, c, params=params)


def _exec(sql: str, params=()) -> int:
    with cx() as c:
        return c.execute(sql, params).rowcount


# ------------------------------------------------------------------ paramètres
def param(cle: str, defaut=None):
    r = _lignes("SELECT valeur FROM parametres WHERE cle=?", (cle,))
    return json.loads(r[0]["valeur"]) if r else defaut


def definir(cle: str, valeur) -> None:
    _exec("INSERT OR REPLACE INTO parametres VALUES (?,?)", (cle, json.dumps(valeur, ensure_ascii=False)))


def version(org: int) -> int:
    return int(param(f"version_{org}", 0))


def modifie(org: int) -> None:
    definir(f"version_{org}", version(org) + 1)


def secret() -> str:
    s = param("secret")
    if not s:
        s = os.urandom(32).hex()
        definir("secret", s)
    return s


def tracer(qui: str, org: int | None, action: str) -> None:
    _exec("INSERT INTO journal VALUES (?,?,?,?)", (maintenant(), qui, org, action))


def journal(org: int | None, n: int = 500) -> list[dict]:
    return _lignes("SELECT j.le, j.qui, o.nom AS org, j.action FROM journal j LEFT JOIN organisations o ON o.id=j.org "
                   "WHERE ? IS NULL OR j.org=? OR j.org IS NULL ORDER BY j.le DESC LIMIT ?", (org, org, n))


# --------------------------------------------------------------- organisations
def organisations() -> list[dict]:
    return _lignes("SELECT id, nom, cree FROM organisations ORDER BY nom")


def organisation(org: int) -> dict | None:
    r = _lignes("SELECT * FROM organisations WHERE id=?", (org,))
    if not r:
        return None
    o = r[0]
    o["regles"] = json.loads(o["regles"] or "{}")
    o["reglages"] = json.loads(o["reglages"] or "{}")
    return o


def creer_organisation(nom: str, modele: str = "") -> int:
    with cx() as c:
        cur = c.execute("INSERT INTO organisations (nom, cree, regles, reglages) VALUES (?,?,?,?)", (nom.strip(), maintenant(), "{}", "{}"))
        org = cur.lastrowid
    if modele:
        for p in lister_projets():
            if p.name == modele:
                pr = Projet.charger(p)
                for h in pr.horaires:
                    enregistrer_horaire(org, h)
                definir_reglages(org, {"tolerance_min": pr.tolerance_min, "fenetre_min": pr.fenetre_min,
                                       "ecart_sortie_min": pr.ecart_sortie_min, "heure_bascule": pr.heure_bascule,
                                       "horaire_defaut": pr.horaire_defaut, "ordre_preference": pr.ordre_preference})
    return org


def renommer_organisation(org: int, nom: str) -> None:
    _exec("UPDATE organisations SET nom=? WHERE id=?", (nom.strip(), org))


def supprimer_organisation(org: int) -> None:
    with cx() as c:
        for t in ("agents", "pointages", "horaires", "feries", "conges", "validations", "periodes", "paie_lignes"):
            c.execute(f"DELETE FROM {t} WHERE org=?", (org,))
        c.execute("DELETE FROM organisations WHERE id=?", (org,))


def regles(org: int) -> Regles:
    o = organisation(org) or {}
    return Regles.depuis(o.get("regles"))


def definir_regles(org: int, r: Regles) -> None:
    _exec("UPDATE organisations SET regles=? WHERE id=?", (json.dumps(r.to_dict(), ensure_ascii=False), org))
    modifie(org)


def definir_reglages(org: int, d: dict) -> None:
    o = organisation(org)
    reg = {**(o["reglages"] if o else {}), **d}
    _exec("UPDATE organisations SET reglages=? WHERE id=?", (json.dumps(reg, ensure_ascii=False), org))
    modifie(org)


def projet(org: int) -> Projet:
    o = organisation(org) or {"nom": "", "reglages": {}}
    r = o["reglages"]
    hs = [Horaire(**{k: v for k, v in h.items() if k in Horaire.__dataclass_fields__}) for h in horaires(org)]
    p = Projet(nom=o["nom"], tolerance_min=int(r.get("tolerance_min", 15)), fenetre_min=int(r.get("fenetre_min", 120)),
               ecart_sortie_min=int(r.get("ecart_sortie_min", 30)), heure_bascule=r.get("heure_bascule", "13:00"),
               ordre_preference=r.get("ordre_preference", []), horaire_defaut=r.get("horaire_defaut", ""), horaires=hs)
    if not p.horaire_defaut and hs:
        p.horaire_defaut = hs[0].nom
    return p


# ---------------------------------------------------------------- utilisateurs
def _hash(mdp: str, sel: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", mdp.encode(), bytes.fromhex(sel), 200_000).hex()


def nb_utilisateurs() -> int:
    return _lignes("SELECT COUNT(*) AS n FROM utilisateurs")[0]["n"]


def creer_utilisateur(login: str, nom: str, role: str, mdp: str, orgs: str = "*") -> None:
    sel = os.urandom(16).hex()
    _exec("INSERT INTO utilisateurs VALUES (?,?,?,?,?,1,?,?)", (login.strip().lower(), nom, role, sel, _hash(mdp, sel), maintenant(), orgs))


def changer_mdp(login: str, mdp: str) -> None:
    sel = os.urandom(16).hex()
    _exec("UPDATE utilisateurs SET sel=?, hash=? WHERE login=?", (sel, _hash(mdp, sel), login))


def modifier_utilisateur(login: str, nom: str, role: str, actif: bool, orgs: str) -> None:
    _exec("UPDATE utilisateurs SET nom=?, role=?, actif=?, orgs=? WHERE login=?", (nom, role, int(actif), orgs, login))


def verifier(login: str, mdp: str) -> dict | None:
    r = _lignes("SELECT * FROM utilisateurs WHERE login=?", (login.strip().lower(),))
    if r and r[0]["actif"] and hmac.compare_digest(_hash(mdp, r[0]["sel"]), r[0]["hash"]):
        return utilisateur(r[0]["login"])
    return None


def utilisateur(login: str) -> dict | None:
    r = _lignes("SELECT login, nom, role, actif, orgs FROM utilisateurs WHERE login=?", (login,))
    return r[0] if r and r[0]["actif"] else None


def utilisateurs() -> list[dict]:
    return _lignes("SELECT login, nom, role, actif, orgs, cree FROM utilisateurs ORDER BY login")


def orgs_autorisees(u: dict) -> list[dict]:
    tout = organisations()
    if u["role"] == "admin" or (u.get("orgs") or "*") == "*":
        return tout
    ids = {int(x) for x in str(u["orgs"]).split(",") if x.strip().isdigit()}
    return [o for o in tout if o["id"] in ids]


# ---------------------------------------------------------------------- horaires
def horaires(org: int) -> list[dict]:
    return _lignes("SELECT nom, debut, fin, service, entree_de, entree_a, sortie_de, sortie_a FROM horaires WHERE org=? ORDER BY nom", (org,))


def enregistrer_horaire(org: int, h: Horaire, ancien_nom: str | None = None) -> None:
    with cx() as c:
        if ancien_nom and ancien_nom != h.nom:
            c.execute("DELETE FROM horaires WHERE org=? AND nom=?", (org, ancien_nom))
            c.execute("UPDATE agents SET horaire=? WHERE org=? AND horaire=?", (h.nom, org, ancien_nom))
        c.execute("INSERT OR REPLACE INTO horaires VALUES (?,?,?,?,?,?,?,?,?)",
                  (org, h.nom, h.debut, h.fin, h.service, h.entree_de, h.entree_a, h.sortie_de, h.sortie_a))
    modifie(org)


def supprimer_horaire(org: int, nom: str) -> None:
    _exec("DELETE FROM horaires WHERE org=? AND nom=?", (org, nom))
    modifie(org)


# ------------------------------------------------------------------------ agents
def agents(org: int) -> pd.DataFrame:
    a = _df("SELECT id AS ID, nom AS Nom, service AS Service, mode AS Mode, taux AS Taux, horaire AS Horaire, jours AS Jours, "
            "actif AS Actif FROM agents WHERE org=?", (org,))
    a["Actif"] = a.Actif.astype(bool)
    a["Mode"] = a.Mode.map(mode_normalise)
    return a.sort_values(["Service", "Nom", "ID"]).reset_index(drop=True)


def agent(org: int, ident: str) -> dict | None:
    r = _lignes("SELECT id, nom, service, mode, taux, horaire, jours, actif FROM agents WHERE org=? AND id=?", (org, ident))
    if r:
        r[0]["mode"] = mode_normalise(r[0]["mode"])
    return r[0] if r else None


def enregistrer_agents(org: int, df: pd.DataFrame) -> int:
    lignes = [(org, str(r.ID), r.Nom or "", r.Service or "", mode_normalise(r.Mode), float(getattr(r, "Taux", 0) or 0), r.Horaire or "",
               r.Jours or "Lun-Ven", int(bool(r.Actif)), maintenant())
              for r in df.fillna({"Actif": True}).fillna("").itertuples(index=False)]
    with cx() as c:
        c.executemany("INSERT OR REPLACE INTO agents VALUES (?,?,?,?,?,?,?,?,?,?)", lignes)
    modifie(org)
    return len(lignes)


def ajouter_agents_inconnus(org: int, p: pd.DataFrame, horaire_defaut: str) -> int:
    vus = p.groupby("ID").agg(Nom=("Nom", "first"), Service=("Service", lambda s: s[s != ""].mode().iloc[0] if (s != "").any() else ""))
    with cx() as c:
        avant = c.execute("SELECT COUNT(*) FROM agents WHERE org=?", (org,)).fetchone()[0]
        c.executemany("INSERT OR IGNORE INTO agents VALUES (?,?,?,?,'Suivi si pointages',0,?,'Lun-Ven',1,?)",
                      [(org, i, r.Nom, r.Service, horaire_defaut, maintenant()) for i, r in vus.iterrows()])
        c.executemany("UPDATE agents SET nom=CASE WHEN nom='' OR nom='(Sans nom)' THEN ? ELSE nom END, "
                      "service=CASE WHEN service='' THEN ? ELSE service END WHERE org=? AND id=?",
                      [(r.Nom, r.Service, org, i) for i, r in vus.iterrows()])
        apres = c.execute("SELECT COUNT(*) FROM agents WHERE org=?", (org,)).fetchone()[0]
    return apres - avant


def supprimer_agents_sans_pointages(org: int) -> int:
    n = _exec("DELETE FROM agents WHERE org=? AND id NOT IN (SELECT DISTINCT id FROM pointages WHERE org=?)", (org, org))
    modifie(org)
    return n


# --------------------------------------------------------------------- pointages
def ajouter_pointages(org: int, p: pd.DataFrame) -> int:
    if p.empty:
        return 0
    lignes = [(org, r.ID, r.Nom, r.Service, r.Horodatage.strftime("%Y-%m-%d %H:%M:%S"),
               "" if str(r.Terminal) == Path(str(r.Fichier)).stem else r.Terminal, r.Lecteur, r.Resultat, r.Sens, Path(str(r.Fichier)).name)
              for r in p.fillna("").itertuples(index=False)]
    with cx() as c:
        avant = c.execute("SELECT COUNT(*) FROM pointages WHERE org=?", (org,)).fetchone()[0]
        c.executemany("INSERT OR IGNORE INTO pointages VALUES (?,?,?,?,?,?,?,?,?,?)", lignes)
        apres = c.execute("SELECT COUNT(*) FROM pointages WHERE org=?", (org,)).fetchone()[0]
    modifie(org)
    return apres - avant


def pointage_manuel(org: int, ident: str, quand: dt.datetime, sens: str, qui: str, motif: str) -> None:
    a = agent(org, ident) or {"nom": "", "service": ""}
    _exec("INSERT OR IGNORE INTO pointages VALUES (?,?,?,?,?,?,?,?,?,?)",
          (org, ident, a["nom"], a["service"], quand.strftime("%Y-%m-%d %H:%M:%S"), "Saisie manuelle", "", f"{qui} : {motif}"[:200], sens,
           "Saisie manuelle"))
    modifie(org)


def pointages(org: int, debut: dt.date, fin: dt.date, ident: str | None = None) -> pd.DataFrame:
    sql = ("SELECT id AS ID, nom AS Nom, service AS Service, horodatage AS Horodatage, terminal AS Terminal, lecteur AS Lecteur, "
           "resultat AS Resultat, sens AS Sens, fichier AS Fichier FROM pointages WHERE org=? AND horodatage >= ? AND horodatage < ?")
    params = [org, debut.isoformat(), (fin + dt.timedelta(days=2)).isoformat()]
    if ident:
        sql += " AND id=?"
        params.append(ident)
    p = _df(sql, params)
    p["Horodatage"] = pd.to_datetime(p.Horodatage)
    return p.sort_values(["ID", "Horodatage"]).reset_index(drop=True)


def bornes(org: int) -> tuple[dt.date | None, dt.date | None]:
    r = _lignes("SELECT MIN(horodatage) AS a, MAX(horodatage) AS b FROM pointages WHERE org=?", (org,))[0]
    return (dt.date.fromisoformat(r["a"][:10]) if r["a"] else None, dt.date.fromisoformat(r["b"][:10]) if r["b"] else None)


def fichiers(org: int) -> list[dict]:
    return _lignes("SELECT fichier, COUNT(*) AS n, COUNT(DISTINCT id) AS agents, MIN(horodatage) AS du, MAX(horodatage) AS au "
                   "FROM pointages WHERE org=? GROUP BY fichier ORDER BY MAX(rowid) DESC", (org,))


def supprimer_fichier(org: int, fichier: str) -> int:
    n = _exec("DELETE FROM pointages WHERE org=? AND fichier=?", (org, fichier))
    modifie(org)
    return n


def supprimer_pointages(org: int, debut: dt.date, fin: dt.date) -> int:
    n = _exec("DELETE FROM pointages WHERE org=? AND horodatage >= ? AND horodatage < ?",
              (org, debut.isoformat(), (fin + dt.timedelta(days=1)).isoformat()))
    modifie(org)
    return n


def reinitialiser(org: int, garder_agents: bool) -> dict:
    copie = sauvegarder(f"avant_reinitialisation_org{org}")
    with cx() as c:
        n = {"pointages": c.execute("DELETE FROM pointages WHERE org=?", (org,)).rowcount,
             "décisions": c.execute("DELETE FROM validations WHERE org=?", (org,)).rowcount,
             "agents": 0 if garder_agents else c.execute("DELETE FROM agents WHERE org=?", (org,)).rowcount}
    modifie(org)
    n["sauvegarde"] = copie.name
    return n


# ------------------------------------------------------------- fériés et congés
def feries(org: int) -> list[dict]:
    return _lignes("SELECT date, libelle FROM feries WHERE org=? ORDER BY date", (org,))


def dates_feriees(org: int) -> set[dt.date]:
    return {dt.date.fromisoformat(f["date"]) for f in feries(org)}


def ajouter_ferie(org: int, d: dt.date, libelle: str) -> None:
    _exec("INSERT OR REPLACE INTO feries VALUES (?,?,?)", (org, d.isoformat(), libelle))
    modifie(org)


def supprimer_ferie(org: int, d: str) -> None:
    _exec("DELETE FROM feries WHERE org=? AND date=?", (org, d))
    modifie(org)


def conges(org: int, ident: str | None = None) -> list[dict]:
    sql = ("SELECT c.num, c.id, a.nom, a.service, c.du, c.au, c.type, c.paye, c.motif, c.par, c.le FROM conges c "
           "LEFT JOIN agents a ON a.org=c.org AND a.id=c.id WHERE c.org=?")
    params = [org]
    if ident:
        sql += " AND c.id=?"
        params.append(ident)
    return _lignes(sql + " ORDER BY c.du DESC", params)


def ajouter_conge(org: int, ident: str, du: dt.date, au: dt.date, type_: str, motif: str, par: str) -> None:
    _exec("INSERT INTO conges (org, id, du, au, type, paye, motif, par, le) VALUES (?,?,?,?,?,?,?,?,?)",
          (org, ident, du.isoformat(), au.isoformat(), type_, int(TYPES_CONGES.get(type_, False)), motif, par, maintenant()))
    modifie(org)


def supprimer_conge(org: int, num: int) -> None:
    _exec("DELETE FROM conges WHERE org=? AND num=?", (org, num))
    modifie(org)


def jours_conges(org: int) -> dict:
    res = {}
    for c in conges(org):
        d, f = dt.date.fromisoformat(c["du"]), dt.date.fromisoformat(c["au"])
        while d <= f:
            res[(c["id"], d)] = (c["type"], c.get("motif") or "")
            d += dt.timedelta(days=1)
    return res


# ------------------------------------------------------------------ validations
def validations(org: int) -> dict:
    return {(r["id"], dt.date.fromisoformat(r["date"])): bool(r["payer"])
            for r in _lignes("SELECT id, date, payer FROM validations WHERE org=?", (org,))}


def decisions(org: int) -> dict:
    return {(r["id"], r["date"]): r for r in _lignes("SELECT id, date, payer, motif, par, le FROM validations WHERE org=?", (org,))}


def enregistrer_validations(org: int, choix: list, par: str, motif: str = "") -> None:
    with cx() as c:
        for i, d, p in choix:
            if p is None:
                c.execute("DELETE FROM validations WHERE org=? AND id=? AND date=?", (org, i, d.isoformat()))
            else:
                c.execute("INSERT OR REPLACE INTO validations VALUES (?,?,?,?,?,?,?)", (org, i, d.isoformat(), int(p), motif, par, maintenant()))
    modifie(org)


# ------------------------------------------------------------------- sauvegardes
def sauvegarder(motif: str = "") -> Path:
    d = DOSSIER / "sauvegardes"
    d.mkdir(parents=True, exist_ok=True)
    cible = d / f"nieuwna_{dt.datetime.now():%Y%m%d_%H%M%S}{'_' + motif if motif else ''}.db"
    src = cx()
    b = sqlite3.connect(cible)
    src.backup(b)
    b.close()
    src.close()
    return cible


def sauvegardes() -> list[dict]:
    d = DOSSIER / "sauvegardes"
    if not d.exists():
        return []
    return [{"nom": f.name, "taille": f.stat().st_size, "le": dt.datetime.fromtimestamp(f.stat().st_mtime).strftime("%d/%m/%Y %H:%M")}
            for f in sorted(d.glob("*.db"), key=lambda f: f.stat().st_mtime, reverse=True)]


# ---------------------------------------------------- reprise de l'ancienne base
def reprendre_utilisateurs_anciens() -> int:
    """Au premier lancement : reprend les comptes de l'ancienne application (mêmes mots de passe)."""
    if not ANCIENNE.exists() or nb_utilisateurs():
        return 0
    with sqlite3.connect(ANCIENNE, factory=_Connexion) as a:
        try:
            rows = a.execute("SELECT login, nom, role, sel, hash, actif, cree FROM utilisateurs").fetchall()
        except sqlite3.Error:
            return 0
    with cx() as c:
        c.executemany("INSERT OR IGNORE INTO utilisateurs VALUES (?,?,?,?,?,?,?,'*')", rows)
    return len(rows)


def reprendre_donnees_anciennes(org: int) -> dict:
    if not ANCIENNE.exists():
        return {}
    n = {}
    with sqlite3.connect(ANCIENNE, factory=_Connexion) as a, cx() as c:
        for table, cols in (("agents", 9), ("pointages", 9)):
            try:
                rows = a.execute(f"SELECT * FROM {table}").fetchall()
            except sqlite3.Error:
                continue
            c.executemany(f"INSERT OR IGNORE INTO {table} VALUES ({','.join(['?'] * (cols + 1))})", [(org, *r[:cols]) for r in rows])
            n[table] = len(rows)
        try:
            rows = a.execute("SELECT id, date, payer, motif, par, le FROM validations").fetchall()
            c.executemany("INSERT OR IGNORE INTO validations VALUES (?,?,?,?,?,?,?)", [(org, *r) for r in rows])
            n["validations"] = len(rows)
        except sqlite3.Error:
            pass
    modifie(org)
    return n


# ------------------------------------------------------------------------ photos
EXT_PHOTOS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def _fichier_photo(org: int, ident: str) -> Path:
    import re
    return DOSSIER / "photos" / str(org) / (re.sub(r"[^A-Za-z0-9_-]", "_", str(ident)) + ".jpg")


def photo(org: int, ident: str) -> Path | None:
    f = _fichier_photo(org, ident)
    return f if f.exists() else None


def ids_avec_photo(org: int) -> set[str]:
    d = DOSSIER / "photos" / str(org)
    if not d.exists():
        return set()
    noms = {f.stem for f in d.glob("*.jpg")}
    import re
    return {i for i in agents(org).ID if re.sub(r"[^A-Za-z0-9_-]", "_", str(i)) in noms}


def enregistrer_photo(org: int, ident: str, contenu: bytes) -> None:
    """Recadre en carré, réduit à 480 px et enregistre en JPEG (lève ValueError si ce n'est pas une image)."""
    import io
    try:
        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(contenu))
        im = ImageOps.exif_transpose(im).convert("RGB")
        im = ImageOps.fit(im, (480, 480), method=Image.LANCZOS, centering=(0.5, 0.35))
        sortie = io.BytesIO()
        im.save(sortie, "JPEG", quality=85)
        contenu = sortie.getvalue()
    except ImportError:
        if contenu[:3] != b"\xff\xd8\xff":
            raise ValueError("Installez Pillow pour accepter d'autres formats que le JPEG.")
    except Exception as e:  # noqa: BLE001
        raise ValueError("Ce fichier n'est pas une image lisible.") from e
    f = _fichier_photo(org, ident)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(contenu)


def supprimer_photo(org: int, ident: str) -> None:
    f = _fichier_photo(org, ident)
    if f.exists():
        f.unlink()

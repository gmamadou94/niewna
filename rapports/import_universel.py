"""Lecteur universel d'exports de pointage, toutes marques confondues.

Formats reconnus automatiquement :
- « passages » : une ligne par pointage (ID + date/heure, ou date et heure séparées).
  Hikvision / Hik-Connect, ZKTeco, Suprema BioStar, Dahua, Anviz, Virdi, Uniview, exports RH…
- « journalier » : une ligne par agent et par jour avec entrée / sortie (et éventuellement
  plusieurs paires IN1/OUT1, ou une cellule « 08:01 12:30 13:30 17:05 »).
- « matrice » : une ligne par agent, une colonne par jour, les heures dans les cellules.
- fichiers sans en-tête (ex. ZKTeco attlog.dat : « 101  2025-11-03 08:54:08  1  0 »).

Quand la détection n'est pas sûre, l'interface demande la correspondance des colonnes
une fois ; elle est enregistrée comme « modèle d'import » et réutilisée ensuite.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

DOSSIER_MODELES = Path(__file__).resolve().parent.parent / "modeles_import"

ROLES = {
    "id": "Identifiant (ID, matricule, badge)",
    "nom": "Nom complet",
    "prenom": "Prénom (si séparé)",
    "nom_famille": "Nom de famille (si séparé)",
    "service": "Service / département",
    "horodatage": "Date et heure (même colonne)",
    "date": "Date",
    "heure": "Heure",
    "terminal": "Terminal / appareil / porte",
    "sens": "Sens (entrée / sortie)",
    "resultat": "Résultat (accepté / refusé)",
    "entree": "Heure d'entrée (format journalier)",
    "sortie": "Heure de sortie (format journalier)",
    "heures": "Toutes les heures du jour (une cellule)",
}

SYNONYMES = {
    "id": [r"^id$", r"person id", r"employee id", r"employee no", r"emp(loyee)? ?(no|code|number|id)", r"user ?id", r"^pin$", r"ac ?no",
           r"enroll(ment)? ?(no|number|id)", r"staff (id|no)", r"matricule", r"^badge", r"^code$", r"personnel (no|id)", r"^no$", r"^n[o°]$",
           r"id employe", r"id personne", r"numero", r"^userid$", r"^uid$", r"worker id", r"id number"],
    "nom": [r"^name$", r"full ?name", r"employee name", r"person name", r"user ?name", r"^user$", r"^nom$", r"nom complet", r"^names?$",
            r"nom et prenom", r"nom prenom", r"^employee$", r"^personne$", r"^agent$", r"^employe$", r"^nombre$"],
    "prenom": [r"^first ?name$", r"^prenom", r"given name"],
    "nom_famille": [r"^last ?name$", r"^surname$", r"family name", r"^nom de famille$"],
    "service": [r"department", r"^dept", r"^service", r"departement", r"organi[sz]ation", r"^group", r"^groupe", r"^division", r"^section", r"^direction$", r"^site$"],
    "horodatage": [r"time ?\(client time\)", r"date ?time", r"date ?/ ?time", r"date et heure", r"horodatage", r"check ?time", r"punch ?time",
                   r"event ?time", r"access ?time", r"log ?time", r"clock ?time", r"record ?time", r"verify ?time", r"attendance time", r"^timestamp",
                   r"swipe time", r"transaction time", r"occur(rence)? ?time", r"^time$", r"^date heure"],
    "date": [r"^date$", r"^day$", r"^jour$", r"^fecha$", r"attendance date", r"^date du jour", r"work ?date", r"^data$"],
    "heure": [r"^time$", r"^heure$", r"^hour$", r"^hora$"],
    "terminal": [r"device", r"terminal", r"machine", r"access point", r"check ?point", r"^reader", r"card reader", r"^door", r"^porte", r"^sn$",
                 r"serial", r"^lecteur", r"^appareil", r"^location", r"^lieu", r"^zone", r"^gate", r"^area", r"^controller", r"^source$"],
    "sens": [r"^state$", r"^status$", r"in ?/ ?out", r"check ?type", r"punch ?state", r"punch ?type", r"^direction$", r"^sens$", r"^type$",
             r"attendance status", r"att(endance)? ?type", r"^mode$", r"in out mode", r"event type", r"^etat$", r"^statut$"],
    "resultat": [r"authentication result", r"^result", r"^resultat", r"^event$", r"event description", r"^verification", r"access result", r"^verify ?mode$"],
    "entree": [r"clock ?in", r"check ?in", r"in ?time", r"time ?in", r"^entree", r"^arrivee", r"first ?(in|check)", r"on ?duty", r"^in ?1?$", r"^start$",
               r"^debut", r"^heure d.?entree", r"^heure d.?arrivee", r"^arrival", r"^entrada"],
    "sortie": [r"clock ?out", r"check ?out", r"out ?time", r"time ?out", r"^sortie", r"^depart(?!ement|ment)", r"last ?(out|check)", r"off ?duty", r"^out ?1?$", r"^end$",
               r"^fin$", r"^heure de sortie", r"^heure de depart", r"^departure", r"^salida"],
    "heures": [r"^times$", r"punch(es)?$", r"^records?$", r"^pointages?$", r"attendance record", r"^logs?$", r"punch records", r"^marcajes", r"^horaires? pointes"],
}
EXCLURE = {"id": r"card|carte|serial|device|terminal|door|reader|event", "nom": r"device|door|reader|terminal|event|access",
           "heure": r"work|total|late|early|overtime", "date": r"birth|naissance|hire|embauche"}

MOTS_REFUS = (r"deny|denied|refus|fail|invalid|no permission|unauthori|non autoris|echec|interdit|expired|expire|illegal|unregistered|not registered|"
              r"stranger|inconnu|mismatch|not match|no match|unmatch|timeout|blacklist|anti.?pass|rejet|reject")
MOTS_ENTREE = r"^(in|i|0|entree|entrance|enter|entry|check ?in|clock ?in|c/in|on ?duty|arrivee|ingreso|entrada|in ?1)$|check.?in|entr"
MOTS_SORTIE = r"^(out|o|1|sortie|exit|check ?out|clock ?out|c/out|off ?duty|depart|salida|out ?1)$|check.?out|exit|sort"

RX_HEURE = re.compile(r"(?<!\d)([01]?\d|2[0-3])\s*[:hH.]\s*([0-5]\d)(?:\s*:\s*([0-5]\d))?\s*([AaPp][Mm])?")


class ImportImpossible(Exception):
    """Le fichier n'a pas pu être interprété automatiquement : demander la correspondance."""

    def __init__(self, chemin, message):
        super().__init__(message)
        self.chemin = chemin


@dataclass
class Correspondance:
    format: str = "passages"            # passages | journalier | matrice
    feuille: str = ""
    ligne_entete: int = -1              # -1 = pas d'en-tête
    colonnes: dict = field(default_factory=dict)   # rôle -> index de colonne
    jour_avant_mois: bool | None = None  # 03/11 = 3 novembre ?
    mois_reference: str = ""            # pour une matrice sans date complète : "11/2025"
    confiance: float = 0.0
    signature: str = ""
    modele: str = ""                    # nom du modèle d'import utilisé

    def resume(self) -> str:
        cols = ", ".join(f"{ROLES.get(k, k).split(' (')[0]} = col. {lettre(v)}" for k, v in self.colonnes.items() if isinstance(v, int))
        if "jours" in self.colonnes:
            cols += f", {len(self.colonnes['jours'])} colonnes de jours"
        return f"{self.format} · feuille « {self.feuille} » · en-tête ligne {self.ligne_entete + 1 if self.ligne_entete >= 0 else 'aucune'} · {cols}"


def lettre(i: int) -> str:
    s, i = "", int(i) + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s if s is not None else "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/()]+", " ", s.lower())).strip()


def _vide(v) -> bool:
    if v is None or v is pd.NaT or v is pd.NA:
        return True
    if isinstance(v, float) and np.isnan(v):
        return True
    return str(v).strip() in ("", "-", "--", "nan", "NaT", "None", "null", "N/A", "n/a", "/")


# ----------------------------------------------------------------- chargement
_cache: dict = {}


def charger(chemin: str) -> dict[str, pd.DataFrame]:
    """Toutes les feuilles du fichier, sans en-tête, cellules brutes (mis en cache)."""
    p = Path(chemin)
    cle = (str(p), p.stat().st_mtime)
    if cle in _cache:
        return _cache[cle]
    ext = p.suffix.lower()
    feuilles: dict[str, pd.DataFrame] = {}
    if ext in (".xlsx", ".xlsm", ".xls"):
        try:
            feuilles = pd.read_excel(p, sheet_name=None, header=None, dtype=object)
        except Exception:
            feuilles = {}
        if not feuilles:  # certains .xls de pointeuses sont en réalité du HTML ou du texte
            try:
                feuilles = {f"Tableau {i + 1}": t for i, t in enumerate(pd.read_html(p, header=None))}
            except Exception:
                feuilles = {"texte": _lire_texte(p)}
    elif ext in (".htm", ".html"):
        feuilles = {f"Tableau {i + 1}": t for i, t in enumerate(pd.read_html(p, header=None))}
    elif ext == ".json":
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [data])
        df = pd.DataFrame(data)
        feuilles = {"json": pd.concat([pd.DataFrame([df.columns.tolist()]), pd.DataFrame(df.values)], ignore_index=True)}
    else:  # .csv .txt .dat .log et autres textes
        feuilles = {"texte": _lire_texte(p)}
    # on garde les lignes et colonnes vides pour que les numéros correspondent à ceux d'Excel
    propres = {}
    for k, v in feuilles.items():
        if v is None or not len(v) or v.isna().all().all():
            continue
        lignes = v.notna().any(axis=1)
        v = v.loc[:lignes[lignes].index.max()]
        cols = v.notna().any(axis=0)
        propres[k] = v.loc[:, :cols[cols].index.max()].reset_index(drop=True)
    feuilles = propres
    for k, v in feuilles.items():
        v.columns = range(v.shape[1])
    if len(_cache) > 12:
        _cache.clear()
    _cache[cle] = feuilles
    return feuilles


def _lire_texte(p: Path) -> pd.DataFrame:
    brut = p.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            txt = brut.decode(enc)
            if enc == "utf-16" and "\x00" in txt[:200]:
                continue
            break
        except UnicodeDecodeError:
            continue
    lignes = [l for l in txt.splitlines() if l.strip()]
    if not lignes:
        return pd.DataFrame()
    echant = "\n".join(lignes[:50])
    seps = {"\t": echant.count("\t"), ";": echant.count(";"), ",": echant.count(","), "|": echant.count("|")}
    sep = max(seps, key=seps.get)
    if seps[sep] < len(lignes[:50]) * 0.5:
        # séparateur = espaces (ex. attlog) : on garde date et heure ensemble
        rows = []
        for l in lignes:
            l2 = re.sub(r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})\s+(\d{1,2}:\d{2}(:\d{2})?)", r"\1T\2", l.strip())
            rows.append([c.replace("T", " ") if re.match(r"^\d.*T\d", c) else c for c in re.split(r"\s{1,}", l2)])
        return pd.DataFrame(rows, dtype=object)
    import csv
    rows = list(csv.reader(lignes, delimiter=sep))
    largeur = max(len(r) for r in rows)
    return pd.DataFrame([r + [None] * (largeur - len(r)) for r in rows], dtype=object)


# ------------------------------------------------------------- dates et heures
def _jour_avant_mois(valeurs) -> bool | None:
    """Devine l'ordre jour/mois à partir d'échantillons de texte."""
    jm = mj = 0
    for v in valeurs:
        if isinstance(v, (dt.date, dt.datetime, pd.Timestamp)) or _vide(v):
            continue
        m = re.search(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", str(v))
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12 >= b:
                jm += 1
            elif b > 12 >= a:
                mj += 1
    if jm or mj:
        return jm >= mj
    return None


def en_horodatage(serie: pd.Series, jour_avant_mois: bool | None) -> pd.Series:
    """Convertit une colonne date+heure (texte, Excel, datetime) en Timestamp."""
    def conv(v):
        if _vide(v):
            return pd.NaT
        if isinstance(v, (pd.Timestamp, dt.datetime)):
            return pd.Timestamp(v)
        if isinstance(v, dt.date):
            return pd.Timestamp(v)
        if isinstance(v, (int, float, np.integer, np.floating)):
            f = float(v)
            if 20000 < f < 80000:  # numéro de série Excel
                return pd.Timestamp("1899-12-30") + pd.to_timedelta(f, unit="D")
            if f > 1e9:  # horodatage Unix
                return pd.to_datetime(f / 1000 if f > 1e11 else f, unit="s")
            return pd.NaT
        s = str(v).strip().lstrip("'")
        s = re.sub(r"(?i)\b(lun|mar|mer|jeu|ven|sam|dim|mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s*", "", s)
        s = s.replace("T", " ").replace("h", ":") if re.search(r"\d[Th]\d", s) else s
        try:
            if re.match(r"^\d{4}[-/.]", s):
                return pd.to_datetime(s.replace(".", "-").replace("/", "-"), errors="coerce")
            return pd.to_datetime(s, dayfirst=True if jour_avant_mois is None else jour_avant_mois, errors="coerce")
        except Exception:
            return pd.NaT
    return serie.map(conv)


def en_heure(v) -> int | None:
    """Heure -> minutes depuis minuit."""
    if _vide(v):
        return None
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.timedelta):
        return int(v.total_seconds() // 60) % 1440
    if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
        f = float(v)
        if 0 <= f < 1:
            return int(round(f * 1440)) % 1440
        if 1 <= f < 2400 and f == int(f) and int(f) % 100 < 60 and f >= 100:  # 830 -> 08:30
            return int(f) // 100 * 60 + int(f) % 100
        return None
    toutes = heures_dans(str(v))
    return toutes[0] if toutes else None


def heures_dans(texte: str) -> list[int]:
    res = []
    for m in RX_HEURE.finditer(str(texte)):
        h, mi, ampm = int(m.group(1)), int(m.group(2)), m.group(4)
        if ampm:
            h = h % 12 + (12 if ampm.lower() == "pm" else 0)
        res.append(h * 60 + mi)
    return res


def en_date(v, jour_avant_mois: bool | None) -> dt.date | None:
    t = en_horodatage(pd.Series([v]), jour_avant_mois).iloc[0]
    return None if pd.isna(t) else t.date()


def _ressemble_horodatage(valeurs) -> float:
    ok = n = 0
    for v in valeurs:
        if _vide(v):
            continue
        n += 1
        if isinstance(v, (pd.Timestamp, dt.datetime)) and (v.hour or v.minute or v.second):
            ok += 1
        elif isinstance(v, str) and re.search(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}.{0,3}\d{1,2}:\d{2}", v):
            ok += 1
        elif isinstance(v, (int, float)) and 20000 < float(v) < 80000 and float(v) % 1:
            ok += 1
    return ok / n if n else 0


def _ressemble_date(valeurs) -> float:
    ok = n = 0
    for v in valeurs:
        if _vide(v):
            continue
        n += 1
        if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
            ok += 1
        elif isinstance(v, str) and re.search(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", v):
            ok += 1
        elif isinstance(v, (int, float)) and 20000 < float(v) < 80000:
            ok += 1
    return ok / n if n else 0


def _ressemble_heure(valeurs) -> float:
    ok = n = 0
    for v in valeurs:
        if _vide(v):
            continue
        n += 1
        if en_heure(v) is not None and not (isinstance(v, str) and re.search(r"\d{4}[-/.]\d", v)):
            ok += 1
    return ok / n if n else 0


# ------------------------------------------------------------------- détection
ORDRE_ROLES = ("horodatage", "entree", "sortie", "heures", "prenom", "nom_famille", "id", "nom", "service", "date", "heure", "terminal", "resultat", "sens")


def _role_rang(h: str) -> tuple[str | None, int]:
    """Rôle d'un titre de colonne et force de la correspondance (0 = la plus sûre)."""
    for role in ORDRE_ROLES:
        for rang, rx in enumerate(SYNONYMES[role]):
            if re.search(rx, h) and not (role in EXCLURE and re.search(EXCLURE[role], h)):
                return role, rang
    return None, 99


def _role_entete(h: str) -> str | None:
    return _role_rang(h)[0]


def signature(df: pd.DataFrame, ligne: int) -> str:
    if ligne < 0:
        cle = f"sans-entete-{df.shape[1]}"
    else:
        cle = "|".join(norm(x) for x in df.iloc[ligne].tolist())
    return hashlib.md5(cle.encode()).hexdigest()[:12]


def detecter(df: pd.DataFrame, feuille: str = "") -> Correspondance | None:
    meilleure, score_max = -1, 0
    for i in range(min(40, len(df))):
        roles = [_role_entete(norm(x)) for x in df.iloc[i].tolist() if not _vide(x)]
        sc = len([r for r in roles if r])
        if sc > score_max and any(r in ("id", "nom", "prenom") for r in roles) and any(r in ("horodatage", "date", "heure", "entree", "heures") for r in roles):
            meilleure, score_max = i, sc
    if meilleure >= 0:
        c = _depuis_entete(df, meilleure)
        if c:
            c.feuille = feuille
            return c
    m = _matrice(df)
    if m:
        m.feuille = feuille
        return m
    c = _sans_entete(df)
    if c:
        c.feuille = feuille
    return c


def _depuis_entete(df: pd.DataFrame, i: int) -> Correspondance | None:
    entete = [norm(x) for x in df.iloc[i].tolist()]
    data = df.iloc[i + 1:i + 301]
    cols: dict[str, int] = {}
    rangs: dict[str, int] = {}
    for j, h in enumerate(entete):
        if not h:
            continue
        r, rg = _role_rang(h)
        if r and (r not in cols or rg < rangs[r]):
            cols[r], rangs[r] = j, rg
    # « Direction », « Status »… : sens d'entrée/sortie si le contenu le dit
    for r in ("service", "resultat", "terminal"):
        if r in cols and "sens" not in cols:
            vals = [v for v in data.iloc[:, cols[r]].tolist() if not _vide(v)]
            if vals and sum(1 for v in vals if _sens(v)) > 0.7 * len(vals):
                cols["sens"] = cols.pop(r)
    # « Time » ambigu : date+heure ou heure seule ? on regarde le contenu
    for r in ("horodatage", "heure", "date"):
        if r in cols:
            vals = data.iloc[:, cols[r]].tolist()
            if r == "date" and _ressemble_horodatage(vals) > 0.6:
                cols.setdefault("horodatage", cols.pop("date"))
            elif r == "horodatage" and _ressemble_horodatage(vals) < 0.3 and _ressemble_heure(vals) > 0.6:
                cols.setdefault("heure", cols.pop("horodatage"))
            elif r == "heure" and _ressemble_horodatage(vals) > 0.6:
                cols.setdefault("horodatage", cols.pop("heure"))
    if "horodatage" in cols:
        for r in ("date", "heure"):
            cols.pop(r, None)
    if "id" not in cols:
        if "nom" in cols:
            cols["id"] = cols["nom"]
        else:
            return None
    if "horodatage" in cols or ("date" in cols and "heure" in cols):
        fmt = "passages"
    elif "date" in cols and ("entree" in cols or "sortie" in cols or "heures" in cols):
        fmt = "journalier"
        # paires supplémentaires IN2/OUT2...
        for j, h in enumerate(entete):
            m = re.match(r"^(in|out|entree|sortie|check ?in|check ?out|clock ?in|clock ?out)\s*([2-9])$", h)
            if m and j not in cols.values():
                cols[f"{'entree' if m.group(1).startswith(('in', 'entree', 'check in', 'checkin', 'clock in', 'clockin')) else 'sortie'}{m.group(2)}"] = j
    else:
        return None
    vals = []
    for r in ("horodatage", "date"):
        if r in cols:
            vals += data.iloc[:, cols[r]].tolist()
    conf = 0.6 + 0.1 * min(4, len(cols) - 2)
    return Correspondance(format=fmt, ligne_entete=i, colonnes=cols, jour_avant_mois=_jour_avant_mois(vals), confiance=min(conf, 0.95), signature=signature(df, i))


def _matrice(df: pd.DataFrame) -> Correspondance | None:
    """Une ligne par agent, une colonne par jour (dates ou numéros 1..31)."""
    for i in range(min(30, len(df))):
        ligne = df.iloc[i].tolist()
        jours = {}
        for j, v in enumerate(ligne):
            if _vide(v):
                continue
            if isinstance(v, (dt.date, dt.datetime, pd.Timestamp)):
                jours[j] = v
            elif isinstance(v, str) and re.search(r"\d{1,4}[-/.]\d{1,2}([-/.]\d{1,4})?", v.strip()) and len(v.strip()) <= 16:
                jours[j] = v
            else:
                s = str(v).strip().split(" ")[0].split(".")[0]
                if s.isdigit() and 1 <= int(s) <= 31 and (isinstance(v, (int, float)) or len(str(v).strip()) <= 6):
                    jours[j] = int(s)
        if len(jours) >= 5:
            corps = df.iloc[i + 1:i + 60]
            cells = corps[[c for c in jours]].astype(str).values.ravel()
            if sum(1 for c in cells if heures_dans(c)) < max(1, len(cells) * 0.02):
                continue
            avant = [j for j in range(min(jours)) if j not in jours]
            cols = {}
            entete = [norm(x) for x in ligne]
            for j in avant:
                r = _role_entete(entete[j]) if entete[j] else None
                if r in ("id", "nom", "service") and r not in cols:
                    cols[r] = j
            if "id" not in cols:
                cols["id"] = cols.get("nom", avant[0] if avant else 0)
            cols["jours"] = {str(j): (v.isoformat() if hasattr(v, "isoformat") else v) for j, v in jours.items()}
            titre = " ".join(str(x) for x in df.iloc[:i].values.ravel() if not _vide(x))
            mois = ""
            m = re.search(r"(\d{4})[-/.](\d{1,2})", titre) or re.search(r"(\d{1,2})[-/.](\d{4})", titre)
            if m:
                a, b = m.group(1), m.group(2)
                mois = f"{int(b):02d}/{a}" if len(a) == 4 else f"{int(a):02d}/{b}"
            return Correspondance(format="matrice", ligne_entete=i, colonnes=cols, mois_reference=mois,
                                  jour_avant_mois=_jour_avant_mois([v for v in jours.values() if isinstance(v, str)]),
                                  confiance=0.7 if (mois or all(not isinstance(v, int) for v in jours.values())) else 0.4, signature=signature(df, i))
    return None


def _sans_entete(df: pd.DataFrame) -> Correspondance | None:
    """Fichier sans en-tête (ex. attlog.dat) : on reconnaît les colonnes par leur contenu."""
    ech = df.iloc[:300]
    cols = {}
    for j in range(df.shape[1]):
        vals = ech.iloc[:, j].tolist()
        if "horodatage" not in cols and _ressemble_horodatage(vals) > 0.8:
            cols["horodatage"] = j
    if "horodatage" not in cols:
        for j in range(df.shape[1]):
            vals = ech.iloc[:, j].tolist()
            if "date" not in cols and _ressemble_date(vals) > 0.8:
                cols["date"] = j
            elif "heure" not in cols and _ressemble_heure(vals) > 0.8:
                cols["heure"] = j
        if not ("date" in cols and "heure" in cols):
            return None
    pris = set(cols.values())
    for j in range(df.shape[1]):
        if j in pris:
            continue
        vals = [str(v).strip() for v in ech.iloc[:, j].tolist() if not _vide(v)]
        if not vals:
            continue
        uniques = len(set(vals))
        if re.match(r"^[A-Za-z0-9_\-']{1,20}$", vals[0]) and 1 < uniques < len(vals) and "id" not in cols:
            cols["id"] = j
        elif "nom" not in cols and sum(1 for v in vals if re.search(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}", v)) > len(vals) * 0.6:
            cols["nom"] = j
    if "id" not in cols:
        return None
    vals = ech.iloc[:, cols.get("horodatage", cols.get("date"))].tolist()
    return Correspondance(format="passages", ligne_entete=-1, colonnes=cols, jour_avant_mois=_jour_avant_mois(vals), confiance=0.55, signature=signature(df, -1))


# ---------------------------------------------------------------- modèles
def modeles() -> list[dict]:
    DOSSIER_MODELES.mkdir(exist_ok=True)
    res = []
    for p in sorted(DOSSIER_MODELES.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d["_fichier"] = str(p)
            res.append(d)
        except Exception:
            continue
    return res


def enregistrer_modele(nom: str, c: Correspondance, entete: list | None = None) -> Path:
    DOSSIER_MODELES.mkdir(exist_ok=True)
    d = asdict(c)
    d.update(nom=nom, entete=[str(x) for x in (entete or [])])
    d["modele"] = nom
    p = DOSSIER_MODELES / ((re.sub(r"[^\w\-]+", "_", nom).strip("_") or "modele") + ".json")
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p


def supprimer_modele(fichier: str):
    Path(fichier).unlink(missing_ok=True)


def _modele_pour(feuilles: dict[str, pd.DataFrame]) -> Correspondance | None:
    ms = modeles()
    if not ms:
        return None
    for nom_f, df in feuilles.items():
        for m in ms:
            l = m.get("ligne_entete", -1)
            if l >= len(df):
                continue
            if signature(df, l) == m.get("signature"):
                champs = {k: v for k, v in m.items() if k in Correspondance.__dataclass_fields__}
                c = Correspondance(**champs)
                c.feuille, c.confiance, c.modele = nom_f, 1.0, m.get("nom", "")
                return c
    return None


def analyser(chemin: str) -> Correspondance | None:
    """Correspondance trouvée (modèle enregistré ou détection), ou None."""
    feuilles = charger(chemin)
    if not feuilles:
        return None
    c = _modele_pour(feuilles)
    if c:
        return c
    meilleure = None
    for nom_f, df in feuilles.items():
        c = detecter(df, nom_f)
        if c and (meilleure is None or c.confiance > meilleure.confiance):
            meilleure = c
    return meilleure


# ---------------------------------------------------------------- extraction
def _texte(v) -> str:
    return "" if _vide(v) else str(v).strip()


def _ident(v) -> str:
    return _texte(v).lstrip("'’").strip().removesuffix(".0")


def _sens(v) -> str:
    s = norm(v)
    if not s:
        return ""
    if re.search(MOTS_SORTIE, s):
        return "Sortie"
    if re.search(MOTS_ENTREE, s):
        return "Entrée"
    return ""


def extraire(chemin: str, c: Correspondance) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retourne (pointages acceptés, refusés) au format commun :
    ID, Nom, Service, Horodatage, Terminal, Lecteur, Resultat, Sens, Fichier."""
    feuilles = charger(chemin)
    df = feuilles.get(c.feuille) if c.feuille in feuilles else next(iter(feuilles.values()))
    data = df.iloc[c.ligne_entete + 1:] if c.ligne_entete >= 0 else df
    k = c.colonnes
    nom_fichier = Path(chemin).name

    def col(role):
        j = k.get(role)
        if j is None or (isinstance(j, int) and j >= data.shape[1]):
            return pd.Series([None] * len(data), index=data.index)
        return data.iloc[:, int(j)]

    if c.format == "matrice":
        out = _extraire_matrice(data, c, nom_fichier)
    else:
        ids = col("id").map(_ident)
        if "nom" in k:
            noms = col("nom").map(_texte)
        elif "prenom" in k or "nom_famille" in k:
            noms = (col("prenom").map(_texte) + " " + col("nom_famille").map(_texte)).str.strip()
        else:
            noms = pd.Series([""] * len(data), index=data.index)
        base = pd.DataFrame({"ID": ids, "Nom": noms, "Service": col("service").map(_texte),
                             "Terminal": col("terminal").map(_texte) if "terminal" in k else Path(chemin).stem,
                             "Lecteur": "", "Resultat": col("resultat").map(_texte), "Sens": col("sens").map(_sens)})
        if c.format == "passages":
            if "horodatage" in k:
                ts = en_horodatage(col("horodatage"), c.jour_avant_mois)
            else:
                d = en_horodatage(col("date"), c.jour_avant_mois).dt.normalize()
                m = col("heure").map(en_heure)
                ts = d + pd.to_timedelta(m.astype(float), unit="m")
            base["Horodatage"] = ts
            out = base
        else:  # journalier
            d = en_horodatage(col("date"), c.jour_avant_mois).dt.normalize()
            morceaux = []
            roles_h = sorted(r for r in k if re.match(r"^(entree|sortie)\d*$", r))
            for r in roles_h:
                m = col(r).map(en_heure)
                x = base.copy()
                x["Horodatage"] = d + pd.to_timedelta(m.astype(float), unit="m")
                x["Sens"] = "Entrée" if r.startswith("entree") else "Sortie"
                x["_idx"] = x.index
                morceaux.append(x)
            if "heures" in k:
                for idx, v in col("heures").items():
                    for mn in heures_dans(_texte(v)):
                        x = base.loc[[idx]].copy()
                        x["Horodatage"] = d.loc[idx] + pd.Timedelta(minutes=mn)
                        x["Sens"] = ""
                        x["_idx"] = idx
                        morceaux.append(x)
            out = pd.concat(morceaux).reset_index(drop=True) if morceaux else base.assign(Horodatage=pd.NaT, _idx=base.index)
            # sortie après minuit (sortie avant l'entrée du même jour) -> lendemain
            if "entree" in k and "sortie" in k:
                e = d + pd.to_timedelta(col("entree").map(en_heure).astype(float), unit="m")
                ent = out["_idx"].map(e)
                lendemain = (out.Sens == "Sortie") & out.Horodatage.notna() & ent.notna() & (out.Horodatage < ent)
                out.loc[lendemain, "Horodatage"] = out.loc[lendemain, "Horodatage"] + pd.Timedelta(days=1)
            out = out.drop(columns="_idx")
    out = out[(out.ID != "") & out.Horodatage.notna()].copy()
    out["Fichier"] = nom_fichier
    refuse = out.Resultat.map(lambda r: bool(re.search(MOTS_REFUS, norm(r))) if r else False)
    return out[~refuse].reset_index(drop=True), out[refuse].reset_index(drop=True)


def _extraire_matrice(data: pd.DataFrame, c: Correspondance, nom_fichier: str) -> pd.DataFrame:
    k = c.colonnes
    jours = {int(j): v for j, v in k["jours"].items()}
    ref_m = ref_a = None
    if c.mois_reference:
        m = re.match(r"(\d{1,2})\D+(\d{4})", c.mois_reference)
        if m:
            ref_m, ref_a = int(m.group(1)), int(m.group(2))
    dates = {}
    for j, v in jours.items():
        if isinstance(v, int) or (isinstance(v, str) and v.isdigit()):
            if ref_m:
                try:
                    dates[j] = dt.date(ref_a, ref_m, int(v))
                except ValueError:
                    pass
        else:
            d = en_date(v, c.jour_avant_mois)
            if d and d.year < 1990 and ref_a:
                d = d.replace(year=ref_a)
            if d:
                dates[j] = d
    if not dates:
        raise ImportImpossible(nom_fichier, "Matrice par jour sans mois de référence : indiquez le mois (ex. 11/2025).")
    lignes = []
    for _, r in data.iterrows():
        ident = _ident(r.iloc[k["id"]]) if k.get("id") is not None else ""
        if not ident:
            continue
        nom = _texte(r.iloc[k["nom"]]) if k.get("nom") is not None else ""
        serv = _texte(r.iloc[k["service"]]) if k.get("service") is not None else ""
        for j, d in dates.items():
            hs = heures_dans(_texte(r.iloc[j])) if j < len(r) else []
            for n, mn in enumerate(hs):
                jour = d + dt.timedelta(days=1) if n > 0 and len(hs) == 2 and mn < hs[0] else d
                lignes.append(dict(ID=ident, Nom=nom, Service=serv, Terminal="", Lecteur="", Resultat="", Sens="",
                                   Horodatage=pd.Timestamp(jour) + pd.Timedelta(minutes=mn)))
    return pd.DataFrame(lignes, columns=["ID", "Nom", "Service", "Terminal", "Lecteur", "Resultat", "Sens", "Horodatage"])


def apercu(chemin: str, c: Correspondance, n: int = 12) -> pd.DataFrame:
    ok, ko = extraire(chemin, c)
    x = pd.concat([ok.assign(Etat="accepté"), ko.assign(Etat="refusé")]).sort_values(["ID", "Horodatage"]).head(n)
    return pd.DataFrame({"ID": x.ID, "Nom": x.Nom, "Service": x.Service, "Date et heure": x.Horodatage.dt.strftime("%d/%m/%Y %H:%M"),
                         "Terminal": x.Terminal, "Sens": x.Sens, "État": x.Etat})

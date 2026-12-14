"""Profils de projet : horaires (shifts) et règles de pointage d'un client.

Chaque projet est un fichier JSON dans le dossier « projets ». L'application
peut ainsi traiter les rapports de plusieurs organisations différentes.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .temps import en_minutes

DOSSIER_PROJETS = Path(__file__).resolve().parent.parent / "projets"


@dataclass
class Horaire:
    nom: str
    debut: str  # "08:00"
    fin: str    # "17:00" (si fin <= début : fin le lendemain)
    service: str = ""
    entree_de: str = ""   # fenêtre de pointage d'entrée (vide = début - fenêtre)
    entree_a: str = ""
    sortie_de: str = ""   # fenêtre de pointage de sortie (vide = fin ± fenêtre)
    sortie_a: str = ""

    @property
    def d(self) -> int:
        return en_minutes(self.debut) or 0

    @property
    def f(self) -> int:
        """Fin en minutes, +1440 si le shift finit le lendemain."""
        f = en_minutes(self.fin) or 0
        return f + 1440 if f <= self.d else f

    @property
    def nuit(self) -> bool:
        return self.f > 1440

    @property
    def plage(self) -> str:
        return f"{self.debut}-{self.fin}" + (" (+1j)" if self.nuit else "")

    @property
    def prefixe(self) -> str:
        return re.split(r"\s+Brigade|\s+\d", self.nom)[0].strip()

    def fenetres(self, fenetre_min: int) -> tuple[tuple[int, int], tuple[int, int]]:
        """Fenêtres d'entrée et de sortie en minutes (relatives au jour du shift)."""
        d, f = self.d, self.f
        ea = en_minutes(self.entree_de) if self.entree_de else d - fenetre_min
        eb = en_minutes(self.entree_a) if self.entree_a else d + fenetre_min
        sa = en_minutes(self.sortie_de) if self.sortie_de else f - fenetre_min
        sb = en_minutes(self.sortie_a) if self.sortie_a else f + fenetre_min
        if self.entree_de and ea > d:
            ea -= 1440
        if self.sortie_de and sa < d:
            sa += 1440
        if self.sortie_a and sb < sa:
            sb += 1440
        # les fenêtres ne doivent pas se chevaucher
        if eb >= sa:
            milieu = (d + f) // 2
            eb, sa = min(eb, milieu), max(sa, milieu + 1)
        return (ea, eb), (sa, sb)


@dataclass
class Projet:
    nom: str = "Nouveau projet"
    organisation: str = ""
    tolerance_min: int = 15          # retard / départ anticipé toléré
    fenetre_min: int = 120           # fenêtre de pointage autour du début et de la fin
    ecart_sortie_min: int = 30       # écart minimum entre entrée et sortie le même jour
    heure_bascule: str = "13:00"     # pointage unique après cette heure = sortie
    jours_min_analyse: int = 5       # sous ce nombre de jours : données insuffisantes
    ordre_preference: list[str] = field(default_factory=list)  # préfixes préférés à heures égales
    horaire_defaut: str = ""          # horaire proposé par défaut (ex. DG Brigade 1)
    horaires: list[Horaire] = field(default_factory=list)
    fichier: str = ""

    # ------------------------------------------------------------------ accès
    def horaire(self, nom: str) -> Horaire | None:
        for h in self.horaires:
            if h.nom.strip().lower() == str(nom).strip().lower():
                return h
        return None

    def noms_horaires(self) -> list[str]:
        return [h.nom for h in self.horaires]

    # ------------------------------------------------------------ sauvegarde
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("fichier", None)
        return d

    def enregistrer(self, chemin: Path | None = None) -> Path:
        DOSSIER_PROJETS.mkdir(parents=True, exist_ok=True)
        chemin = Path(chemin) if chemin else DOSSIER_PROJETS / (nom_fichier(self.nom) + ".json")
        chemin.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        self.fichier = str(chemin)
        return chemin

    @classmethod
    def charger(cls, chemin: Path | str) -> "Projet":
        data = json.loads(Path(chemin).read_text(encoding="utf-8"))
        hs = [Horaire(**{k: v for k, v in h.items() if k in Horaire.__dataclass_fields__}) for h in data.pop("horaires", [])]
        p = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__ and k != "fichier"})
        p.horaires = hs
        p.fichier = str(chemin)
        return p


def nom_fichier(nom: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", nom, flags=re.UNICODE).strip().replace(" ", "_")
    return s or "projet"


def lister_projets() -> list[Path]:
    DOSSIER_PROJETS.mkdir(parents=True, exist_ok=True)
    return sorted(DOSSIER_PROJETS.glob("*.json"))


def horaires_depuis_excel(chemin: str) -> list[Horaire]:
    """Importe des horaires depuis un Excel avec les colonnes Nom, Début, Fin (et Service)."""
    import pandas as pd

    df = pd.read_excel(chemin)
    cols = {c: str(c).strip().lower() for c in df.columns}

    def col(*noms):
        for c, n in cols.items():
            if any(x in n for x in noms):
                return c
        return None

    cn, cd, cf, cs = col("nom", "name", "shift", "horaire"), col("début", "debut", "start"), col("fin", "end"), col("service")
    if not (cn and cd and cf):
        raise ValueError("Le fichier doit contenir les colonnes Nom, Début et Fin.")
    res = []
    for _, r in df.iterrows():
        if pd.isna(r[cn]):
            continue
        d, f = en_minutes(r[cd]), en_minutes(r[cf])
        if d is None or f is None:
            continue
        res.append(Horaire(str(r[cn]).strip(), f"{d // 60:02d}:{d % 60:02d}", f"{f // 60:02d}:{f % 60:02d}", str(r[cs]).strip() if cs and not pd.isna(r[cs]) else ""))
    return res

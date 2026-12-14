# Nieuwna — présences et pointage pour la RH (v1.0)

Application web FastAPI de gestion des présences à partir des exports Hik-Connect for Teams et des pointeuses.
**Aucun module de paie** : on calcule des présences, des retards, des absences et des heures, puis on produit des rapports RH.
Utilisateur : Mouhammed Moustapha Niang (Dakar), comptes DEMDIKK et ELOF. Toujours répondre en **français**, de façon concise.

## Lancer / tester
- `lancer_nieuwna.bat` → http://localhost:8502 (l'ancienne plateforme RapportsPointage reste sur 8501).
- Tests : `.venv\Scripts\python -m pytest -q` (25 tests attendus verts).
- Données : `donnees\nieuwna.db`. Au premier lancement, la base du dossier voisin `..\RapportsPointage\donnees\plateforme.db`
  et ses photos sont copiées automatiquement (désactivable avec `NIEUWNA_SANS_REPRISE=1`).
- Python 3.14 dans `.venv` ; garder le code compatible Python 3.11.

## Architecture
- `rapports/presence.py` : moteur. Statuts : À l'heure, Retard, Départ anticipé, Retard + départ anticipé,
  Entrée/Sortie manquante (Décision « À justifier » → « Présence validée » / « Absence validée »), Absent,
  Absence justifiée (colonne Situation = type), Férié, Hors planning ; heures sup (`HS (min)`) ;
  « Pointé pendant : <type> » quand un agent pointe pendant une absence justifiée.
  Modes de suivi : « Suivi permanent » (absences comptées même sans pointage) et « Suivi si pointages ».
  `mode_normalise()` convertit les anciennes valeurs Journalier/Mensuel/Non payé.
- `serveur/rapports_rh.py` : catalogue de 27 rapports (CATALOGUE / RAPPORTS) ; chaque fonction (Donnees) -> (DataFrame, note).
  Routes : `/rapports`, `/rapports/{cle}`, `/rapports/{cle}/excel`, `/rapports/{cle}/pdf`, `/rapports/pack.xlsx`.
- `serveur/fiche_pdf.py` : fiche de présence mensuelle par agent et `tableau()` = PDF générique de n'importe quel rapport.
- `serveur/app.py`, `base.py`, `calculs.py`, `indicateurs.py`, `templates/`, `static/` : comme dans RapportsPointage, sans paie.
- La colonne SQL `taux` et les tables `periodes` / `paie_lignes` restent en base pour compatibilité, mais ne sont plus utilisées.

## Règles de travail
- Ajouter un rapport = une fonction dans `rapports_rh.py` + une ligne dans CATALOGUE ; le test `test_parcours_complet`
  vérifie automatiquement l'affichage, l'export Excel et le PDF de chaque rapport.
- Ne jamais committer `donnees/`, `logs/`, `.venv/` (données personnelles des agents).
- Historique des équipements de pointage (terminaux, réglages Hik-Connect) : @HISTORIQUE_EQUIPEMENTS.md

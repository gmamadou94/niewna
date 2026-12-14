# Nieuwna

Application web de **gestion des présences et du pointage** pour un service RH, à partir des exports Hik-Connect for Teams et des
pointeuses au format tableau (Excel ou CSV). Il n'y a pas de module de paie : Nieuwna calcule les présences, les retards, les absences
et les heures, puis les met à disposition dans des rapports prêts à imprimer ou à exporter.

Les données restent sur le PC ou le serveur où l'application est installée.

## 1. Installation et lancement (Windows)

1. Installez **Python 3.10 ou plus récent** (https://www.python.org/downloads/), en cochant **« Add python.exe to PATH »**.
2. Placez le dossier `Nieuwna` à côté de l'ancien dossier `RapportsPointage` (par exemple `Documents\DEMDIKK\Nieuwna`).
3. Double-cliquez sur **`lancer_nieuwna.bat`**. La première fois, il installe les bibliothèques (2 à 5 minutes, Internet nécessaire).
4. Le navigateur s'ouvre sur **http://localhost:8502**. L'ancienne plateforme (port 8501) peut tourner en même temps.

**Reprise des données.** Au premier lancement, si le dossier voisin `RapportsPointage\donnees\plateforme.db` existe, Nieuwna le copie
automatiquement : comptes utilisateurs, organisations (DEMDIKK, ELOF), agents, pointages, horaires, absences justifiées, fériés,
décisions et photos. L'ancienne base n'est pas modifiée. Les anciens modes « Journalier » et « Mensuel » deviennent « Suivi permanent »,
et « Non payé » devient « Suivi si pointages ».

**Accès depuis d'autres postes.** Lancez une fois `ouvrir_acces_reseau.bat` en administrateur, puis ouvrez `http://NOM-DU-PC:8502`.

**Sauvegarde.** `sauvegarder_base.bat` copie `donnees\nieuwna.db` dans `donnees\sauvegardes` (à planifier chaque jour).

## 2. Ce que fait Nieuwna

| Menu | Rôle |
|---|---|
| Tableau de bord | Taux de présence, ponctualité, absences, heures, anomalies à traiter, présence jour par jour, par département |
| Présences | Vues jour par jour, grille agent × jour, par shift, synthèse par agent, par département, pointages bruts ; export Excel ; fiches PDF |
| Rapports RH | 27 rapports prêts à l'emploi, chacun affichable, exportable en Excel et imprimable en PDF, plus un dossier Excel complet |
| Indicateurs RH | Absentéisme, indice de Bradford, ponctualité et heures sur 1 à 12 mois, classement des départements |
| Anomalies | Journées avec une entrée ou une sortie manquante : valider la présence, compter absent, ou saisir le pointage manquant |
| Agents | Suivi, département, horaire, jours de travail, photo ; fiche individuelle avec calendrier et fiche de présence PDF |
| Horaires / Analyse des horaires | Shifts (y compris de nuit) et proposition automatique des horaires à partir des pointages |
| Absences et fériés | Absences justifiées typées et jours fériés |
| Pointages et imports | Import universel (Hik-Connect, pointeuses), suppression d'un fichier ou d'une période, remise à zéro |
| Lecteurs connectés | Lecture directe des pointeuses, à heures fixes : Hik-Connect for Teams (cloud), terminal Hikvision (ISAPI), ZKTeco (réseau ou ADMS en temps réel), Suprema BioStar 2, Anviz CrossChex Cloud, dossier d'exports toute marque |

### Lecteurs connectés

| Type | Ce qu'il faut | Remarque |
|---|---|---|
| Hik-Connect for Teams | AppKey + SecretKey (Hik-Connect › Team › API Integration) | Tous les terminaux Hikvision de l'équipe, rien à installer sur les sites |
| Terminal Hikvision (ISAPI) | IP, compte admin du terminal | Le serveur doit joindre le terminal (même réseau, VPN ou Tailscale) |
| ZKTeco réseau | IP, port 4370, Comm Key | Lit la mémoire de la pointeuse sans l'effacer |
| ZKTeco ADMS / Push | Numéro de série ; dans la pointeuse : Cloud Server = adresse de Nieuwna, port 80 | Temps réel, la pointeuse envoie |
| Suprema BioStar 2 | Adresse du serveur, identifiant | Authentifications réussies uniquement |
| Anviz CrossChex Cloud | API Key + API Secret | |
| Dossier d'exports | Dossier sur le serveur | Toute marque : chaque fichier déposé est importé puis rangé dans `traites` |

Chaque lecteur a un bouton « Tester » (lecture des dernières 24 h sans rien enregistrer, avec un exemple des données reçues)
et « Synchroniser ». Les passages automatiques ont lieu aux heures choisies (13:00 et 21:00 par défaut) ; le premier remonte 7 jours.
Clés et mots de passe sont chiffrés dans la base.

### Situations de pointage gérées

- À l'heure, retard, départ anticipé, retard + départ anticipé (avec tolérance réglable) ;
- entrée manquante, sortie manquante : « à justifier », puis « présence validée » ou « absence validée » ;
- absent (non justifié) ;
- absence justifiée, avec son type : congé annuel, maladie, accident du travail, maternité / paternité, mission, formation, permission,
  récupération, télétravail, repos compensateur, évènement familial, absence autorisée, grève, mise à pied, autre ;
- jour férié ;
- travail hors planning (jour de repos ou non planifié) ;
- pointage pendant une absence justifiée ou un férié (signalé) ;
- shifts de nuit (sortie le lendemain), heures supplémentaires au-delà de la fin du shift (seuil réglable) ;
- saisie manuelle d'un pointage oublié, avec motif et traçabilité.

### Rapports RH

- **Journalier** : feuille de présence du jour, présents, absents, retardataires.
- **Retards, départs et anomalies** : détail des retards, départs anticipés, pointages manquants, classement de ponctualité.
- **Absences** : non justifiées, justifiées (détail et par type), pointages pendant une absence, assiduité et Bradford, agents sans aucun pointage.
- **Temps de travail** : heures par agent, heures supplémentaires, travail hors planning, synthèse par shift.
- **Récapitulatifs** : récapitulatif mensuel par agent, grille de présence (codes P/R/D/A/J/F/H), par département, évolution jour par jour.
- **Pointages et lecteurs** : premier et dernier passage, journal brut, activité par lecteur, agents sur plusieurs lecteurs, corrections et validations.

Chaque rapport se filtre par période, département, agent (et jour pour les rapports journaliers).

## 3. Rôles

Administrateur (tout), RH (imports, agents, horaires, absences, anomalies, rapports), Chef de site (consulter, trancher les anomalies),
Gestionnaire et Consultation (tableaux de bord et rapports).

## 4. Pour les développeurs

- `rapports/` : lecture des fichiers et moteur de présence (`presence.py`), sans interface.
- `serveur/` : FastAPI + Jinja2 (`app.py`), base SQLite (`base.py`), centre de rapports (`rapports_rh.py`), PDF (`fiche_pdf.py`).
- Tests : `.venv\Scripts\python -m pytest -q`.
- Dossier de données : `donnees\` (variable `NIEUWNA_DONNEES` pour le changer).

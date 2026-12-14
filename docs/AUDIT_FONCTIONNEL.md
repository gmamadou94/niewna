# Audit fonctionnel de Nieuwna

Version 1.0 de l'application, état au 14 décembre 2026.
Audit réalisé sur le code installé sur le serveur `nieuwna` et sur l'historique d'utilisation enregistré dans l'application.
Les anomalies marquées « vérifié » ont été reproduites par un test sur le serveur.

## 1. À quoi sert Nieuwna

Nieuwna transforme les passages enregistrés par les pointeuses en informations RH : qui était présent, qui est arrivé en retard,
qui est parti tôt, qui était absent avec ou sans justificatif, combien d'heures ont été faites. Elle produit ensuite des tableaux
de bord, des fiches de présence par agent et des rapports prêts à imprimer ou à exporter en Excel.

Elle ne calcule pas de salaire. Le module de paie de l'ancienne application (RapportsPointage) a été retiré.

Elle est prévue pour plusieurs organisations sur la même installation. Aujourd'hui il y en a deux : DEMDIKK et ELOF.

## 2. Le chemin d'un pointage, de la porte au rapport

1. **La pointeuse** reconnaît l'agent (visage, empreinte, carte ou code) et enregistre l'heure.
   Chez DEMDIKK, ce sont des terminaux Hikvision reliés au compte Hik-Connect for Teams, une porte par site (« POINTAGE COLOBANE », « POINTAGE PALAIS 1 », etc.).
2. **La récupération** se fait de deux façons possibles :
   - export d'un fichier depuis Hik-Connect (Access Record), puis import dans Nieuwna, écran « Pointages et imports » ;
   - lecture automatique par un « lecteur connecté » (Hik-Connect par API, terminal Hikvision, ZKTeco, Suprema, Anviz), deux fois par jour.
   Aujourd'hui, **seule la première est utilisée** : aucun lecteur connecté n'est configuré.
3. **Le rattachement à l'agent** se fait par l'identifiant (ID) de la pointeuse. Un ID inconnu crée automatiquement un nouvel agent.
4. **Le calcul** compare, pour chaque agent et chaque jour, les passages à l'horaire prévu de l'agent (son shift) et à ses jours de travail.
   Il en sort un statut par journée (voir section 4).
5. **La RH tranche** les journées incomplètes (entrée ou sortie manquante) dans l'écran « Anomalies » : présence validée, absence validée,
   ou saisie du pointage oublié avec un motif.
6. **Les rapports** reprennent ces statuts et ces décisions.

## 3. Les écrans, un par un

| Écran | Ce qu'il fait | Qui s'en sert |
|---|---|---|
| Tableau de bord | Taux de présence et de ponctualité du mois, retards, absences, heures, anomalies à traiter, courbe jour par jour, classement par département | Tous |
| Présences | Six vues de la même période : jour par jour, grille agent × jour, par shift, synthèse par agent, par département, pointages bruts. Export Excel et fiches PDF | Tous |
| Indicateurs RH | Absentéisme, indice de Bradford, ponctualité et heures sur 1, 3, 6 ou 12 mois | Tous |
| Anomalies | Liste des journées avec une entrée ou une sortie manquante, avec une suggestion (« valider » si l'agent a l'habitude d'oublier de badger la sortie) | RH, chef de site |
| Agents | Liste des agents : département, horaire, jours de travail, mode de suivi, photo. Modification en masse, import et export Excel. Fiche individuelle avec calendrier du mois et fiche PDF | RH |
| Rapports RH | 27 rapports en 6 familles (journalier, retards, absences, temps de travail, récapitulatifs, pointages et lecteurs), chacun en écran, Excel et PDF, plus un dossier Excel complet | Tous |
| Horaires | Définition des shifts (début, fin, fenêtres d'entrée et de sortie), y compris les shifts de nuit. DEMDIKK en a 35 (brigades par direction) | RH |
| Absences et fériés | Saisie des absences justifiées (15 types : congé, maladie, mission, formation…) et des jours fériés | RH |
| Pointages et imports | Import de fichiers de toute marque, reconnaissance automatique des colonnes ou correspondance manuelle, suppression d'un fichier ou d'une période, remise à zéro | RH |
| Lecteurs connectés | Paramétrage des lectures automatiques des pointeuses, avec bouton « Tester » | RH |
| Analyse des horaires | Propose un horaire et des jours de travail pour chaque agent à partir de ses pointages réels | RH |
| Règles de présence | Tolérance de retard, seuil des heures supplémentaires, traitement des journées incomplètes | Administrateur |
| Organisations, Utilisateurs, Historique, Sauvegardes | Administration | Administrateur |

## 4. Comment l'application décide du statut d'une journée

Pour chaque agent et chaque jour, l'application regarde d'abord si l'agent devait travailler ce jour-là (ses jours de travail, par exemple Lun-Ven),
puis compare ses passages à son horaire.

| Statut | Règle |
|---|---|
| À l'heure | Entrée avant le début du shift plus la tolérance (15 min par défaut), sortie après la fin moins la tolérance |
| Retard | Entrée après le début du shift plus la tolérance |
| Départ anticipé | Sortie avant la fin du shift moins la tolérance |
| Entrée manquante / Sortie manquante | Un seul passage dans la journée. Statut « À justifier » jusqu'à la décision de la RH |
| Absent | Jour prévu sans aucun passage et sans justificatif |
| Absence justifiée | Jour couvert par une absence saisie (congé, maladie…) |
| Férié | Jour férié saisi |
| Hors planning | Passages un jour où l'agent n'était pas prévu |

Deux modes de suivi existent par agent :

- **Suivi permanent** : l'agent est attendu tous ses jours de travail, et un jour sans passage compte comme absence ;
- **Suivi si pointages** : l'agent n'apparaît que s'il a pointé au moins une fois dans la période. C'est le mode donné d'office aux agents créés par un import.

Exemple. Un agent en shift 08:00-17:00 badge à 08:20 et 17:05 : il est en retard de 20 minutes (au-delà des 15 de tolérance).
S'il badge seulement à 08:20, la journée est « Sortie manquante, à justifier ».

Les heures supplémentaires comptent le temps au-delà de la fin du shift, à partir de 30 minutes (réglable). Un jour de repos travaillé compte entièrement.

## 5. Ce qui fonctionne bien

- L'import accepte presque tous les formats de fichiers de pointeuse et mémorise les correspondances de colonnes.
- Les shifts de nuit (sortie le lendemain) sont gérés.
- Le catalogue de rapports est large et chaque rapport sort en Excel et en PDF.
- Les décisions de la RH, les saisies manuelles et les exports sont tracés dans un historique.
- Une sauvegarde est faite automatiquement avant chaque remise à zéro ou suppression d'organisation.
- L'analyse des horaires aide à affecter un shift à des centaines d'agents d'un coup.

## 6. Anomalies constatées

### F1. Une journée validée « en absence » reste comptée présente (vérifié)

Quand la RH tranche une sortie manquante en « Absence validée », la décision est bien enregistrée sur la journée,
mais **les totaux ne bougent pas** : la journée reste dans « Jours présents », n'apparaît pas dans « Absences », et le taux de présence reste le même.
Une journée encore « À justifier » est aussi comptée présente.

Test sur le serveur : un agent avec 4 journées complètes et 1 sortie manquante affiche 5 jours présents et 100 % de présence,
que la journée soit à justifier ou validée en absence.

Conséquence : le travail de validation fait dans « Anomalies » n'a pas d'effet sur le tableau de bord, la synthèse par agent,
les fiches de présence et les récapitulatifs. C'est l'anomalie la plus importante pour un usage RH.

### F2. Le taux de présence par département ne se calcule pas comme celui des agents (vérifié)

Pour un agent, les jours de congé et les fériés sont retirés des jours dus. Pour un département, ils ne le sont pas.

Test : un agent présent 3 jours et en congé 2 jours sur une semaine affiche 100 % sur sa fiche et dans le tableau de bord,
mais son département affiche 60 %. Les classements par département pénalisent donc les services où l'on prend ses congés.

### F3. Des données ELOF sont dans l'organisation DEMDIKK

Le 14/12, le fichier « rapport septembre elof.csv » a été importé dans l'organisation DEMDIKK (journal de l'application).
Ce sont les 270 pointages actuellement présents dans DEMDIKK. Rien n'empêche d'importer un fichier dans la mauvaise organisation
ni n'avertit quand les identifiants ne ressemblent pas à ceux de l'organisation.

### F4. Des décisions survivent à la suppression des pointages

DEMDIKK contient 201 décisions de validation (100 en absence, 101 en présence) prises sur un fichier supprimé depuis.
Elles restent en base et s'appliqueront de nouveau, sans le dire, si un fichier contenant les mêmes agents et les mêmes jours est réimporté.

### F5. Validation en masse sans contrôle

Le bouton « accepter toutes les suggestions » a servi à valider 362 journées en présence d'un seul clic le 10/12,
avec un motif automatique. Il n'y a ni plafond, ni second regard, ni distinction entre ce qui a été vérifié et ce qui a été accepté en bloc.

### F6. Les agents sont créés automatiquement à l'import, sans étape de contrôle

Le 10/12, un import Hik-Connect a créé 754 agents d'un coup, avec l'horaire par défaut et le mode « Suivi si pointages ».
Tant que chaque agent n'a pas reçu son vrai horaire, ses retards, départs anticipés et heures supplémentaires sont calculés sur un horaire qui n'est pas le sien.
Les nouveaux agents ne sont pas mis en évidence pour être complétés.

### F7. Les lecteurs connectés ne sont pas utilisés

Toute la donnée passe par des exports manuels de fichiers, importés puis supprimés à plusieurs reprises (une vingtaine d'imports et de suppressions entre le 30/11 et le 14/12).
L'application ne garde donc pas d'historique continu. Les indicateurs sur 3, 6 ou 12 mois ne peuvent pas encore fonctionner.

### F8. Tous les profils voient tout

Les profils Chef de site, Gestionnaire et Consultation voient tous les agents de l'organisation, tous les sites,
ainsi que les écrans Agents, Horaires, Absences et Règles de présence (en lecture).
Un chef de site ne peut pas être limité à son site. Ce point sera traité par le chantier RBAC.

### F9. Points mineurs

- Le profil « Gestionnaire » (code `compta`) est un reste du module de paie et n'a plus de rôle propre.
- Le calcul s'arrête silencieusement au dernier jour qui contient des pointages : un mois en cours paraît complet.
- Une partie des pages refait tout le calcul du mois à chaque affichage. Avec 754 agents sur un mois, l'attente devient sensible.

## 7. Sécurité et fiabilité, en bref

Détail dans le rapport technique. Corrigé le 14/12 : la fuite de connexions qui faisait planter le service, et l'accès en HTTPS.
Restent à traiter :

- les noms de département importés peuvent injecter du code dans trois pages (faille de type XSS) ;
- la réception directe des pointeuses ZKTeco n'a pas d'authentification ;
- pas de limite aux tentatives de connexion ;
- pas de sauvegarde automatique ni hors du serveur.

## 8. Recommandations, par ordre de priorité

1. Corriger F1 et F2 avant toute utilisation des chiffres en réunion ou en décision RH.
2. Nettoyer DEMDIKK (F3, F4) puis repartir d'un import propre, une organisation par client.
3. Mettre en place un lecteur connecté Hik-Connect pour DEMDIKK, afin d'avoir un historique continu sans manipulation de fichiers (F7).
4. Ajouter une étape « nouveaux agents à compléter » après chaque import (F6) et encadrer la validation en masse (F5).
5. Rôles paramétrables avec périmètre par site et par département (F8), dans le cadre de la refonte.

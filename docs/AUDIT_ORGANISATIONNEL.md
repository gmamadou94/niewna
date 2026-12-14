# Audit organisationnel de Nieuwna

État au 14 décembre 2026.
Cet audit ne porte pas sur ce que fait le logiciel, traité dans l'audit fonctionnel, mais sur la façon dont il est construit, installé, exploité et utilisé :
qui fait quoi, avec quels accès, selon quelles règles, et ce qui se passe quand quelque chose casse.

## 1. Le dispositif aujourd'hui

| Élément | Situation |
|---|---|
| Logiciel | Nieuwna v1.0, développé par le propriétaire du projet, successeur de RapportsPointage (qui tourne encore sur un PC Windows, port 8501) |
| Serveur | Machine Ubuntu `nieuwna`, 10 Go de mémoire, 455 Go de disque dont 2 % utilisés. Lieu physique, alimentation de secours et responsable à préciser |
| Accès réseau | Uniquement par Tailscale (réseau privé), compte Tailscale personnel. HTTPS actif depuis le 14/12 : https://nieuwna.tailc85d0a.ts.net |
| Clients | DEMDIKK (11 portes de pointage Hikvision sur Hik-Connect for Teams) et ELOF, sur la même installation |
| Utilisateurs de l'application | Un seul compte, `admin` |
| Code source | Copie de travail sur un PC Windows, copie installée sur le serveur. Dépôt GitHub privé depuis le 14/12 |
| Données | Une base SQLite sur le serveur, avec les photos des agents. Phase de test : 16 agents et 541 pointages en base au 14/12 |

## 2. Rôles et responsabilités

Aujourd'hui, une seule personne tient tous les rôles : elle développe, déploie, administre le serveur, configure les pointeuses dans Hik-Connect,
importe les fichiers, tranche les anomalies et produit les rapports. Les connexions se font souvent tard le soir (01:37, 23:42 dans le journal).

C'est efficace en phase de test, mais trois risques en découlent :

- **personne d'autre ne sait faire** : en cas d'absence, rien ne remonte, rien n'est validé, rien n'est réparé ;
- **pas de séparation des tâches** : la même personne paramètre les règles, importe les données et valide les présences, sans second regard ;
- **la RH n'est pas encore dans la boucle** : les décisions de présence (valider une absence, accepter une suggestion) sont des décisions RH, prises aujourd'hui par l'administrateur.

Proposition de répartition à valider avec DEMDIKK :

| Activité | Responsable | Valide | Consulté | Informé |
|---|---|---|---|---|
| Enrôlement des agents dans Hik-Connect (ID, département, accès aux portes) | Administrateur Hik-Connect DEMDIKK | DRH | Chef de site | Administrateur Nieuwna |
| Horaires et jours de travail des agents | RH | DRH | Chef de site | |
| Absences justifiées, fériés | RH | | Chef de site | |
| Anomalies de pointage d'un site | Chef de site | RH | | Agent |
| Clôture du mois et diffusion des rapports | RH | DRH | | Direction |
| Règles de présence (tolérance, heures sup) | DRH | Direction | Représentants du personnel | Tous |
| Comptes utilisateurs et droits | Administrateur Nieuwna | DRH | | |
| Serveur, sauvegardes, mises à jour | Administrateur Nieuwna | Propriétaire | | |

## 3. Comptes et accès

| Constat | Risque | Recommandation |
|---|---|---|
| Un seul compte `admin` dans l'application | Le journal indique « admin » pour toutes les actions : impossible de savoir qui a validé quoi | Un compte nominatif par personne, dès l'arrivée du premier utilisateur RH |
| Accès au serveur par mot de passe, transmis par messagerie le 14/12 | Le mot de passe sert aussi pour `sudo` (droits complets sur la machine) | Changer ce mot de passe, passer à des clés SSH nominatives et fermer la connexion par mot de passe |
| Une clé SSH privée nommée `yes` dans le dossier personnel du serveur | Clé créée par erreur, sans usage connu | La supprimer |
| Réseau Tailscale sur un compte personnel | Si ce compte est perdu ou fermé, plus personne n'accède au serveur | Passer le réseau sur un compte au nom de la structure, avec au moins deux administrateurs |
| Mots de passe administrateur des terminaux visibles sur des photos (noté dans l'historique des équipements) | Toute personne ayant vu les photos peut reconfigurer un terminal | Changer ces mots de passe et le code de vérification Hik-Connect, comme déjà prévu dans la liste « reste à faire » |
| Clés d'API des lecteurs chiffrées avec une clé conservée dans la même base | Une copie de la base suffit à les relire | Clé de chiffrement séparée de la base |

## 4. Séparation entre clients

DEMDIKK et ELOF partagent la même installation, la même base et le même compte administrateur.
Le 14/12, un fichier ELOF a été importé dans l'organisation DEMDIKK sans que rien ne l'empêche.

Si les deux clients restent sur la même installation, il faut au minimum des comptes limités à une organisation et un contrôle à l'import.
Pour des clients sans lien entre eux, une installation par client est plus simple à expliquer et à garantir.

## 5. Cycle de vie du logiciel

**Comment ça se passe aujourd'hui.** Le code est modifié sur un PC Windows. Le script `deployer_sur_serveur.bat` compresse le dossier du PC,
l'envoie et **remplace tout le code du serveur** par celui du PC. Il n'y avait pas de gestion de versions avant le 14/12, pas d'environnement de test,
et les tests automatiques ne peuvent pas tourner sur le serveur (l'outil de test n'y est pas installé).

**Risque immédiat.** Le 14/12, une correction a été faite directement sur le serveur (fuite de connexions qui arrêtait le service).
Le prochain lancement de `deployer_sur_serveur.bat` depuis le PC **effacera cette correction**, et la panne reviendra.
Avant tout nouveau déploiement, le PC doit récupérer le code depuis GitHub.

**Ce qu'il faut mettre en place.**

1. GitHub comme seule référence du code. Toute modification passe par un commit, qu'elle vienne du PC ou d'ailleurs.
2. Déploiement depuis GitHub uniquement, d'une version identifiée, jamais d'une copie de dossier.
3. Une installation de test séparée (même serveur, autre port et autre base) pour essayer une version avant de l'installer pour les utilisateurs.
4. Les tests automatiques lancés avant chaque déploiement.
5. Une note de version courte à chaque mise à jour, pour les utilisateurs RH.

**Deux applications en parallèle.** RapportsPointage (port 8501, avec paie) tourne encore à côté de Nieuwna.
Il faut décider de la date d'arrêt de l'ancienne application, pour éviter des chiffres différents selon l'outil consulté.

## 6. Données, sauvegardes et conformité

| Constat | Recommandation |
|---|---|
| Aucune sauvegarde automatique : seulement des copies manuelles ou faites avant une remise à zéro | Sauvegarde automatique chaque nuit |
| Les sauvegardes sont sur le même disque que la base | Copie hors du serveur (autre machine ou stockage externe), chiffrée |
| Aucune restauration n'a été testée | Un essai de restauration par trimestre |
| La base contient des données personnelles de salariés (identité, présence, absences avec motif, photos) | Déclaration du traitement à la CDP (loi sénégalaise 2008-12) par l'employeur, durée de conservation définie, information des salariés |
| Les motifs d'absence peuvent révéler des données sensibles (maladie, accident du travail) | Limiter la vue du motif aux profils RH |
| Les données sont importées puis supprimées à répétition (une vingtaine d'imports et de suppressions en deux semaines) | Une fois en production, ne plus supprimer : corriger et tracer |

## 7. Référentiel des agents

Aujourd'hui, l'identité d'un agent existe à trois endroits : dans Hik-Connect (ID et département), dans le terminal lui-même (fiches locales),
et dans Nieuwna, qui crée l'agent automatiquement à partir de l'ID trouvé dans le fichier importé.

L'historique des équipements montre déjà les conséquences : une fiche locale « ID 1 » sur trois terminaux attribuait les passages d'une personne à une autre.

Règles proposées :

- **Hik-Connect est la référence** pour l'identité, l'ID (le matricule RH) et le département. Aucune personne n'est créée directement sur un terminal. Cette règle est déjà écrite dans l'historique des équipements, il faut la tenir.
- **Nieuwna est la référence** pour l'horaire, les jours de travail et le mode de suivi.
- L'ID de pointage doit être le matricule RH, pour pouvoir croiser avec la paie et les dossiers du personnel.
- Le nom de la porte (« POINTAGE SITE ») donne le site. Chaque nouveau site a sa porte et son département, comme déjà pratiqué.

## 8. Processus RH à formaliser

1. **Mensuel** : import ou synchronisation, vérification des nouveaux agents, traitement des anomalies par les chefs de site puis par la RH,
   saisie des absences justifiées, **clôture du mois** à date fixe, puis diffusion des rapports. Après clôture, les décisions du mois ne se modifient plus sans trace.
2. **Validation des anomalies** : la suggestion automatique aide, mais l'acceptation en bloc doit rester exceptionnelle, avec un motif saisi par une personne.
3. **Nouveaux agents** : un agent créé par l'import reste « à compléter » tant que la RH ne lui a pas donné son horaire.
4. **Changement de règles** : toute modification de la tolérance ou du seuil des heures supplémentaires est décidée par la DRH, datée et annoncée,
   car elle change tous les chiffres, y compris ceux des mois passés.

## 9. Documentation

Points positifs : le README décrit bien l'usage, et l'historique de configuration des équipements est tenu avec précision.

À compléter :

- un guide d'exploitation du serveur (démarrer, arrêter, mettre à jour, restaurer une sauvegarde, renouveler le certificat) ;
- un guide utilisateur par profil (RH, chef de site, consultation) ;
- le README est écrit pour une installation Windows sur un poste. Il doit décrire l'installation actuelle, sur serveur.

## 10. Déjà fait le 14/12

- Correction de la fuite de connexions qui arrêtait le service.
- Accès en HTTPS avec un certificat reconnu, renouvelé automatiquement.
- Code versionné dans un dépôt GitHub privé, sans les données.

## 11. Plan d'action

| Délai | Action |
|---|---|
| Cette semaine | Récupérer le code GitHub sur le PC avant tout déploiement. Changer le mot de passe du serveur et ceux des terminaux. Mettre en place la sauvegarde automatique hors serveur |
| Avant la mise en service RH | Comptes nominatifs, répartition des rôles validée avec DEMDIKK, nettoyage des données de test, corrections F1 et F2 de l'audit fonctionnel, date d'arrêt de RapportsPointage |
| Pendant la refonte | Rôles paramétrables avec périmètre par site, installation de test, déploiement depuis GitHub, clôture mensuelle |
| Ensuite | Lecteur connecté Hik-Connect, guides utilisateurs, déclaration CDP, réseau Tailscale au nom de la structure |

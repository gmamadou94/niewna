# Historique — configuration des équipements de pointage DEMDIKK
_Dernière mise à jour : 09/12/2026. Aucun mot de passe ni code de vérification dans ce fichier._

## 1. Parc existant — Hik-Connect for Teams, compte contrôle d'accès DEMDIKK
Groupe : **ACCESS POINT DDD SITES**. Toutes les portes sont en ligne.

| Porte | État au 08/12/2026 |
|---|---|
| POINTAGE COLOBANE | En ligne |
| POINTAGE THIAROYE | En ligne |
| POINTAGE LIBERTE 5 | En ligne |
| POINTAGE PALAIS 2 | En ligne |
| POINTAGE POSTE DE… | En ligne |
| POINTAGE ATELIER DE… | En ligne |
| POINTAGE DIRECTIO… | En ligne |
| POINTAGE PALAIS 1 | En ligne (ajoutée le 08/12/2026) |
| POINTAGE LECLERC | En ligne (ajoutée le 09/12/2026) |
| POINTAGE OUAKAM L7 | En ligne (ajoutée le 09/12/2026) |
| POINTAGE AEROPORT LSS | En ligne (ajoutée le 09/12/2026) |

Le compte vidéo et le compte contrôle d'accès sont séparés.

## 2. Nouveau terminal — site PALAIS 1

### Identification
- Modèle : **DS-K1T344MFX-E1** (MinMoe, gamme Value). Notice de démarrage UD37555B.
- Méthodes d'identification : visage (double caméra), empreinte, carte M1, code, QR code.
- Écran tactile 4,5". Capacité : 3 000 personnes, visages, empreintes et cartes ; 150 000 événements.
- **Pas de Wi-Fi** (fiche technique : « Not support »). Réseau filaire 10/100 Mb/s uniquement.
- Alimentation : PoE (802.3at) ou 12 V CC 1 A.
- Numéro de série : **GW5097398**.
- Firmware : V4.47.0 build 250722.
- Adresse MAC : 88:de:39:98:30:df.

### Étapes réalisées le 08/12/2026, chez l'utilisateur
1. **Branchement** sur le switch PoE Hikvision **DS-3E1510P-EI/M** (IP 192.168.1.64,
   passerelle 192.168.1.1).
2. **Activation** sur l'écran du terminal (« Activation via Password ») avec le mot de passe
   admin choisi par l'utilisateur.
3. **SADP** :
   - Le terminal apparaît en 192.168.1.2.
   - Un premier essai en DHCP échoue : il prend l'adresse de secours 192.0.0.64 et SADP
     affiche l'erreur 2011 (Device timeout).
   - Correction : IP fixe 192.168.1.200 / 255.255.255.0, passerelle 192.168.1.1.
   - Hik-Connect activé et code de vérification créé (6 à 12 lettres ou chiffres).
4. **Interface web** (https://192.168.1.200, compte admin) :
   - Heure : le terminal était à GMT+8, environ 8 h d'avance. Réglé sur GMT+00:00 (Dublin,
     Edinburgh, London), heure d'été désactivée, synchronisé avec le PC.
   - TCP/IP : DNS 8.8.8.8 et 8.8.4.4.
   - Device Access › Hik-Connect : activé, serveur par défaut litedev.hik-connect.com,
     case « Custom » décochée.
5. **Problème « Offline »** : le terminal n'avait pas accès à Internet. Le PC était en Wi-Fi
   et le terminal n'a pas de Wi-Fi. Solutions proposées :
   - câble entre la box et le port UPLINK du switch ;
   - partage de la connexion Internet du PC (adresses 192.168.137.x) ;
   - pont Wi-Fi vers Ethernet ;
   - routeur 4G.
6. **Ajout au compte DEMDIKK** : le terminal est en ligne, porte « PALAIS 1 » dans le groupe
   ACCESS POINT DDD SITES.

### Reste à faire, sans ajout de personnes
- [x] 09/12 : porte renommée **POINTAGE PALAIS 1**. Lecteurs renommés
      GW5097398-Cardreader 01 et 02.
- [x] 09/12 : configuration de POINTAGE PALAIS 2 recopiée avec « Copy to » (Basic Information
      et Card Reader) :
      - contact de porte NF, bouton de sortie NO, verrouillage à la fermeture ;
      - ouverture 5 s, ouverture prolongée 15 s ;
      - authentification Face/Fingerprint/Card/PIN, sans direction ;
      - empreinte niveau 3/100000 ;
      - visage : seuils 1:N et 1:1 à 92, reconnaissance d'une seule personne, anti-usurpation
        niveau General ;
      - détection d'arrachement activée.
- [x] Point de pointage : le compte est réglé sur « Set All Devices as Attendance Check
      points », donc PALAIS 1 est inclus automatiquement.
- [x] Niveau d'accès « Palais 1 » (modèle All-day) : il existait déjà, il contient
      uniquement POINTAGE PALAIS 1 et n'a aucune personne.
- [x] 09/12 : appareil déplacé dans le groupe **DRH**, comme les autres (Device › Resource
      Management › Move to Other Groups).
- [ ] Supprimer la personne « test » (ID 1) créée sur le terminal.
- [ ] Changer le mot de passe admin et le code de vérification : ils ont été visibles sur
      des photos.
- [ ] Sur le site : réseau en DHCP ou IP fixe du réseau de Palais 1, câble vers le routeur
      Internet du site. Vérifier l'heure, si possible en NTP (pool.ntp.org).
- [ ] Faire un test de pointage et vérifier l'export vers la plateforme Paie & Pointage.

## 3. Nouveau terminal — site LECLERC (09/12/2026)
- Modèle : **DS-K1T344MFX-E1**, numéro de série **GW5097319**. Ajouté au compte par
  l'utilisateur, puis déplacé le 09/12 dans le groupe **DRH**, comme les autres.
- Configuration recopiée depuis **POINTAGE DIRECTION GENERALE** avec « Copy to »
  (Basic Information et Card Reader). Résultat : 1 porte configurée, 0 échec.
  - contact de porte NF, bouton de sortie NO, verrouillage à la fermeture ;
  - ouverture 5 s, ouverture prolongée 15 s ;
  - authentification Face/Fingerprint/Card/PIN ; empreinte niveau 3/100000 ;
  - anti-usurpation niveau General ; détection d'arrachement activée.
- Corrections manuelles après la copie, qui avait inversé les deux lecteurs :
  - lecteurs renommés GW5097319-Cardreader 01 et 02 ;
  - seuils visage remis comme sur la Direction Générale : 90 sur le lecteur 1, 92 sur le
    lecteur 2.
- Point de pointage : automatique (« Set All Devices as Attendance Check points »).
- Aucune personne ajoutée.

## 3 bis. Nouveau terminal — site OUAKAM L7 (09/12/2026, soir)
- Modèle : **DS-K1T344MFX-E1**, numéro de série **GW5097420**. Ajouté par l'utilisateur, puis
  déplacé dans le groupe **DRH**.
- Configuration recopiée depuis **POINTAGE DIRECTION GENERALE** avec « Copy to » (1 porte
  configurée, 0 échec). Mêmes réglages que LECLERC.
- Porte renommée **POINTAGE OUAKAM L7** (au lieu de « DS-K1T344MFX-E1(GW5097420) »).
- Lecteurs renommés GW5097420-Cardreader 01 et 02. Seuils visage : 90 sur le lecteur 1,
  92 sur le lecteur 2.
- Point de pointage automatique. Aucune personne ajoutée.

## 3 ter. Nouveau terminal — site AEROPORT (09/12/2026, soir)
- Modèle : **DS-K1T344MFX-E1**, numéro de série **GW5097405**. Ajouté par l'utilisateur, puis
  déplacé dans le groupe **DRH**.
- Configuration recopiée depuis **POINTAGE DIRECTION GENERALE** avec « Copy to ». Mêmes
  réglages que LECLERC et OUAKAM L7.
- Porte renommée **POINTAGE AEROPORT**, puis **POINTAGE AEROPORT LSS** le 09/12 à 22 h 36, à la demande de l'utilisateur. Lecteurs renommés GW5097405-Cardreader 01 et 02.
  Seuils visage : 90 sur le lecteur 1, 92 sur le lecteur 2.
- Point de pointage automatique. Aucune personne ajoutée.

## 3 quater. Correction du 09/12 au soir — Authentication Interval
- « Copy to » ne copie **pas** les paramètres de l'appareil lui-même. Ils se règlent dans la
  porte › Remote Configuration › Access Control › Access Control Parameters ›
  Authentication Settings.
- Valeurs de référence (POINTAGE DIRECTION GENERALE, lecteur Main) : Recognition Interval
  3 s, **Authentication Interval 60 s**.
- Authentication Interval passé de 0 à **60 s** (lecteur Main), avec le message « Save
  succeeded » sur :
  - LECLERC (GW5097319) ;
  - OUAKAM L7 (GW5097420) ;
  - AEROPORT LSS (GW5097405).
- [ ] PALAIS 1 (GW5097398) : à faire dès qu'il sera en ligne (il est hors ligne).

## 3 quinquies. Personne locale « test », ID 1 (09/12 au soir)
- LECLERC, OUAKAM L7 et AEROPORT LSS contenaient chacun une personne créée directement sur
  l'appareil : **ID 1**, rôle Administrator, avec le visage de l'utilisateur.
- Problème constaté : un pointage de l'utilisateur sur OUAKAM L7 (22:35) a été attribué dans
  Hik-Connect à **ALIOU BADARA SENE**, la personne qui porte l'ID 1 dans le compte, et refusé
  (« Person Expired »).
- À la demande de l'utilisateur, cette personne locale a été renommée **Elmoustapha** sur les
  3 terminaux (message « Save succeeded »). L'Employee ID ne peut pas être modifié sur le
  terminal et reste 1.
- Correction du 09/12 à 22 h 50 :
  - personne **Elmoustapha** créée dans Hik-Connect : ID **ELM001**, département POINTAGES DDD
    TEAM, utilisation de l'application désactivée ;
  - accès « All-Day » sur POINTAGE LECLERC, POINTAGE OUAKAM L7 et POINTAGE AEROPORT LSS ;
    la fiche a été envoyée automatiquement aux 3 terminaux ;
  - fiche locale ID 1 supprimée des 3 terminaux (message « Deleted »). Le conflit avec
    ALIOU BADARA SENE est résolu sur ces 3 terminaux.
- [ ] Visage d'ELM001 à enregistrer : la fiche n'a pas encore de visage.
- [ ] PALAIS 1 : supprimer l'ID 1 local dès qu'il sera en ligne.

## 3 sexies. Noms des appareils (09/12 à 23 h 25)
- Jusque-là, seules les **portes** avaient été renommées. Les **appareils** s'appelaient encore
  « DS-K1T344MFX-E1(GW…) » (Device › Resource Management).
- Appareils renommés, avec le message « Operation completed » :
  - GW5097398 → POINTAGE PALAIS 1 ;
  - GW5097319 → POINTAGE LECLERC ;
  - GW5097420 → POINTAGE OUAKAM L7 ;
  - GW5097405 → POINTAGE AEROPORT LSS.
- Règle : renommer à la fois la porte (Access Control) et l'appareil (Resource Management).

## 3 septies. Départements (Person) — 09/12 à 23 h 50
- Créés sous POINTAGES DDD TEAM, vides pour l'instant : **PALAIS 1**, **LECLERC**,
  **OUAKAM L7**, **AEROPORT LSS**.
- AEROPORT LSS est séparé de AIBD H.G.Y.
- Règle : pour chaque nouveau site, créer aussi son département dans Person.

Remarque : PALAIS 1 apparaît hors ligne depuis le 09/12 à 00:12, car il a été débranché après
la configuration. C'est normal jusqu'à son installation sur le site.

## 4. Règles retenues
- Nom des portes : « POINTAGE <SITE> ». Ce nom devient le site ou le département dans la
  plateforme de paie.
- Chaque terminal doit être déclaré comme **Attendance Check Point**, sinon ses passages
  n'apparaissent pas dans les rapports.
- Heure de tous les terminaux : GMT+00:00, sans heure d'été (Dakar).
- Après chaque « Copy to », régler Authentication Interval sur 60 s dans la Remote
  Configuration de l'appareil.
- Les agents sont ajoutés depuis Hik-Connect for Teams, avec des niveaux d'accès, et non
  directement sur l'appareil.

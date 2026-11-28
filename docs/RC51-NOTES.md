# Time Billing 9.2-rc51 — notes de version (préparée, NON déployée)

rc51 = rc50 (en ligne, `be77084`, « 30 jours par défaut ») + le module **Fin d'année** (`campaign/billing-fin-annee`, `0953bc5`), fusionnés par le commit `40b3cfc` sur la branche `campaign/billing-fusion-rc51`. Le module arrive **ÉTEINT** : sans `FIN_ANNEE_ENABLED=1` dans le `.env` du service, l'application se comporte comme rc50 (pages, PDF, contrôles, numérotation ; tout `/fin-annee*` répond 404 ; aucun fichier `fin-annee.db` n'est créé).

**Base de facturation : aucune migration.** Aucune table, colonne, index ni déclencheur ne change par rapport à rc50 : Fin d'année ne lit la base de facturation qu'en lecture seule (`mode=ro`) et range ses propres données dans un fichier séparé, `fin-annee.db`, créé seulement quand le drapeau est allumé. Répété sur une base fictive par `outils/repeter_migration_rc51.py` (voir « Répétition »).

## Ce qui change par rapport à rc50

1. **Module Fin d'année** (éteint) : relevés UBS, rapprochement des paiements, plan comptable, grand livre (bilan et résultat prévisionnels), impôt estimé, trésorerie, « Et si ? », PDF, aide. Lien « Fin d'année » dans le menu, seulement drapeau allumé (menu « Plus » du téléphone : à côté du lien « Mot de passe », conflit résolu dans `40b3cfc`).
2. **Les choix du propriétaire du 24/11/2026** (section suivante).
3. **Fichiers de service** : `procedure/docker-compose.prod.yml` et `…staging.yml` transmettent `FIN_ANNEE_ENABLED` (vide par défaut = éteint) ; `procedure/backup-quotidien.sh` copie aussi `fin-annee.db` quand elle existe. **Écrits dans le dépôt, rien n'est appliqué sur le serveur.**

## Les 6 choix du propriétaire (24/11/2026, 13:07-13:09, page « fin-annee-activation ») et ce qui en est fait

| # | Question | Réponse | Ce qui est fait dans rc51 | Preuve |
|---|---|---|---|---|
| 1 | Copie de secours hors du serveur | « Oui, chiffrée », **à condition que le disque du serveur soit chiffré** | Constat du superviseur : le disque de prod-1 **n'est pas chiffré** → `fin-annee.db` **n'est PAS envoyée** hors du serveur. `backup-offsite.sh` n'est pas modifié (il n'accepte que `quotidiennes/timebilling-*.db`) ; les copies Fin d'année vivent dans un dossier à part qu'il ne lit pas. À rouvrir si le disque devient chiffré. | `tests.test_rc51_sauvegarde_fin_annee` (`test_rien_n_est_envoye_hors_du_serveur`) |
| 2 | Copie de chaque nuit | « Oui, modifier » | `procedure/backup-quotidien.sh` : après la copie de la facturation (inchangée, vérifiée d'abord), copie en ligne de `/data/fin-annee.db` **si elle existe** : même API de sauvegarde SQLite (source en lecture seule), mêmes contrôles `integrity_check` + `foreign_key_check`, droits 600, `SHA256SUMS` propre, même rétention (30 quotidiennes, 12 mensuelles), dossier à part `$BACKUP_BASE/fin-annee/quotidiennes` et `…/mensuelles`. Un échec de cette partie fait sortir le script en erreur mais ne touche jamais la sauvegarde de facturation du jour. Fichier absent : rien n'est copié ni créé. | `tests.test_rc51_sauvegarde_fin_annee` (7 tests : script joué pour de vrai sur une copie de `procedure/`, faux `docker`, bases fictives) ; les 66 tests existants de la garde des scripts restent verts |
| 3 | Montants d'impôt dans le calendrier | « Seulement la date » | `app/fin_annee/tresorerie/calendrier.py` : l'événement garde l'intitulé (et le libellé saisi) et la date ; le texte ne contient plus ni le montant, ni « payé depuis le compte », et il est le même que le montant soit saisi ou non. Page `/calendrier` et fichier `/calendrier.ics` ; l'écran Trésorerie garde le montant (et le dit). Le flux d'abonnement public n'en contenait déjà aucune. | `tests.test_rc51_calendrier_sans_montant` (5 tests ; 3 d'entre eux échouent sur l'ancien code, vérifié) ; `tests.test_fin_annee_tresorerie` (2 assertions adaptées) |
| 4 | Valeur d'une heure non facturée | « Zéro » | **Déjà 0 par défaut** (`grandlivre.service.cout_horaire` : aucune valeur saisie = 0 ; aucune migration n'en pose une) : **aucun code modifié**. | `tests.test_rc51_cout_horaire_zero` (5 tests : base neuve, première ouverture par l'application, grand livre avec 40 h non facturées → 0 au bilan, écran, aucune autre valeur par défaut dans le code) |
| 5 | Relecture par la fiduciaire | « Pas maintenant » | Rien à coder ; les mentions « à vérifier » restent à l'écran. | — |
| 6 | Allumer | « Oui » | Ligne `FIN_ANNEE_ENABLED: ${FIN_ANNEE_ENABLED:-}` dans les fichiers compose de production et de staging (absente ou vide = éteint) ; séquence ci-dessous. | `tests.test_rc51_activation_compose` (4 tests) |

**Point d'attention (choix 3)** : le libellé que le propriétaire tape lui-même pour une échéance (par exemple « Acompte provisionnel n° 1 ») reste affiché dans le calendrier, tel quel. S'il y écrit un montant, ce montant apparaîtra. Ne pas mettre de montant dans ce libellé.

## Mise en ligne puis allumage — séquence exacte (pour la personne qui gère le serveur)

Rien de ce qui suit n'a été exécuté. Chaque étape suit la procédure existante (`procedure/`, `docs/POLITIQUE-DEPLOIEMENT-PRODUCTION.md`) ; le détail du module est dans `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md`.

**Étape 0 — commit figé et paquet.** Les commits de cette préparation sont faits par le superviseur (voir le rapport `docs/rapports/BILL-RC51-PREPARER.md`), puis `outils/preparer_release.py <sha> rc51 …` sur le commit figé (suite complète verte exigée ; produit `prod-rc51.conf`). Dans la copie figée sans dépôt git, `tests.test_rc51_repeter_migration` est **ignoré** (il a besoin de `git archive be77084`) : c'est attendu.

**Étape 1 — sauvegarde.** `procedure/20-backup.sh` (sauvegarde fraîche de `timebilling.db`, base arrêtée) ; vérifier la dernière sauvegarde de nuit avec `verifier-sauvegarde.sh`.

**Étape 2 — mise en ligne de rc51 ÉTEINT.** `rotate-secrets.sh` (écrit `.env.rc51`, **sans** `FIN_ANNEE_ENABLED`), puis `10-preflight.sh` → `30-rehearse.sh` → `40-deploy.sh` → `50-verify.sh`. `40-deploy.sh` installe `procedure/docker-compose.prod.yml` (qui porte maintenant la ligne `FIN_ANNEE_ENABLED: ${FIN_ANNEE_ENABLED:-}`) ; comme le `.env` ne la définit pas, le conteneur reçoit une valeur vide = éteint. **Contrôles** :
- `/health` répond `9.2-rc51` ;
- `/fin-annee` répond **404** (connecté ou non, GET comme POST) ; pas de lien « Fin d'année » dans le menu, ni dans « Plus » du téléphone ;
- **aucun fichier** `/data/fin-annee.db` (`ls -l /opt/time-billing-v9/data/`) ;
- factures identiques : `50-verify.sh` (effectifs et empreintes des saisies, factures, mandats, paramètres) ; PDF d'une facture émise et d'un brouillon identiques à rc50 (répété sur base fictive : contrôles C2, C3 de la répétition).

**Étape 3 — copie de chaque nuit (choix 2).** Installer le nouveau `procedure/backup-quotidien.sh` à l'endroit d'où le cron le lance, puis **ré-approuver** les empreintes : `CONFIRM_SAUVEGARDE=OUI-<AAAAMMJJ> procedure/approuver-sauvegarde.sh --ecrire`. **Sans cette ré-approbation, la garde refuse le script modifié et plus aucune copie de nuit n'est faite, facturation comprise** (comportement voulu de la garde ; test `test_le_script_modifie_doit_etre_re_approuve`). Lancer une fois à la main (commande du cron) : le journal doit dire « fin-annee.db absente du volume (Fin d'année jamais allumé) : rien à copier » et la sauvegarde de facturation doit être là comme d'habitude. Ne rien changer à `backup-offsite.sh` (choix 1).

**Étape 4 — allumage.** Ajouter **une ligne** au fichier `/opt/time-billing-v9/.env` (mode 600, ne jamais l'afficher) : `FIN_ANNEE_ENABLED=1`, puis recréer le conteneur par la procédure habituelle (`docker compose up -d` dans `/opt/time-billing-v9`). **Contrôles, avant même de se connecter** : `/data/fin-annee.db` existe (créée et migrée au démarrage, version 8, ~156 Ko vide), droits `-rw-------`, propriétaire 10001 ; si le fichier n'est pas là, le dossier `/data` n'est pas inscriptible par l'uid 10001 : **éteindre** (étape 6) et corriger les droits du volume. Puis connecté : lien « Fin d'année » présent (menu de gauche et « Plus » du téléphone, à côté de « Mot de passe ») ; `/fin-annee/vue-ensemble` s'ouvre (« Aucun relevé ») ; facturation inchangée (`50-verify.sh`). La nuit suivante, la copie de nuit doit produire `$BACKUP_BASE/fin-annee/quotidiennes/fin-annee-<horodatage>.db` (journal : « sauvegarde Fin d'année … intégrité ok »).

**Étape 5 — premier relevé UBS = le test.** Le propriétaire importe **un seul mois récent** (camt.053 de préférence). Attendu : « cohérent au centime », contreparties lisibles. **Si le relevé est refusé : ne rien modifier sur le serveur**, garder le message (codes seulement) et corriger le profil d'import dans le dépôt (aucun vrai fichier UBS n'a jamais été vu). Ensuite seulement : bilan d'ouverture, taux de l'avis de taxation, reste de l'année. Puis télécharger la sauvegarde Fin d'année (bouton de « Relevés UBS ») sur un poste du propriétaire.

**Étape 6 — retour arrière : éteindre.** Retirer la ligne `FIN_ANNEE_ENABLED=1` du `.env` (ou la laisser vide) et recréer le conteneur. Le module disparaît, `/fin-annee*` répond 404 ; `fin-annee.db` reste sur le disque, intacte et ignorée ; **la facturation est exactement celle d'avant : aucune restauration de `timebilling.db`**. Retour au code rc50 si nécessaire : `procedure/90-rollback.sh` (répété sur base fictive : contrôles E3 à E5, rc50 ignore `fin-annee.db` même avec le drapeau posé). Retours plus profonds (supprimer les tables ou le fichier) : `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` § 4, **drapeau éteint seulement**.

**À chaque mise à jour suivante** : `rotate-secrets.sh` régénère le `.env` **sans** `FIN_ANNEE_ENABLED` ; il faut remettre la ligne après chaque redéploiement, sinon le module s'éteint (sans perte de données : il réapparaît dès qu'on la remet).

## Répétition de la migration rc50 → rc51

`outils/repeter_migration_rc51.py` (test : `tests.test_rc51_repeter_migration`) : code rc50 extrait par `git archive be77084` dans un dossier temporaire privé, base fictive construite par rc50 (600 factures émises gelées, 3 brouillons, ~2 700 saisies), démarrages en sous-processus, aucun conteneur, aucun port, aucun réseau. Résultat : **30 contrôles, 0 échec** — schéma de facturation identique (base neuve et base remplie) ; drapeau absent : comptes de lignes et empreinte métier identiques, 404, aucun `fin-annee.db`, mêmes pages (9 écrans) et mêmes PDF (8) que rc50 ; drapeau allumé : `fin-annee.db` créée au démarrage, v8, 0600, facturation inchangée, PDF identiques ; retour : drapeau éteint (404, fichier non touché) et code rc50 sur les mêmes données (404, pages et PDF de rc50, fichier non touché). L'ancien outil `outils/repeter_migration_rc50.py` (BILL-RC50-REPETITION, avant la fusion) reste valable et vert.

`outils/repetition_fin_annee.py` (répétition complète avec gunicorn local, hors suite) prend désormais **rc50** comme « ancien code » du retour arrière n° 4 ; **il n'a pas été relancé** dans cette préparation (il ouvre des ports locaux choisis au hasard ; la mission n'autorisait que le port 8765).

## Points connus, non traités
- Le JSON `/backup` de la facturation ne contient toujours pas `fin-annee.db` (conception F8) : la fenêtre de rappel mensuelle (BSAV1) ne parle que de la facturation.
- Le clone de recette ne doit jamais recevoir `fin-annee.db` (données bancaires) : interdiction désormais écrite dans `RUNBOOK-CLONE-ISOLE-RC25.md` (§ 0, contrôle au § 2, rappel § 4.4) ; case du § 1 de `FIN-ANNEE-MISE-EN-PRODUCTION.md` cochée.

## Mise en ligne

rc51 en ligne le 24/11/2026 17:16 WITA, Fin d'année allumé, copie de nuit installée dans `/usr/local/sbin/billing-backup-quotidien.sh` (et non `procedure/backup-quotidien.sh` : le cron n'appelle pas ce dernier).
- Non vérifié : vrai `docker compose`, droits réels du volume, cron réel, thème clair, vrai téléphone, vrai relevé UBS.

## Tests

Joués le 24/11/2026 sur l'arbre de travail de `campaign/billing-fusion-rc51` (fusion `40b3cfc` + changements de BILL-RC51-PREPARER), venv `/root/venvs/rc25-test-venv` :
- a) `tests.test_empreinte_metier` 27 OK · `tests.test_bmdp1_mot_de_passe` 34 OK · `tests.test_calendrier` 61 OK · `tests.test_fin_annee_mobile` 6 OK (128 tests) ;
- b) tous les `tests.test_fin_annee*` et `tests.recette_fin_annee*` : 366 + 325 = **691 tests, OK** (les deux `recette_fin_annee*` sont des modules d'aide sans test propre) ;
- c) suite complète `run_tests_parallel.py -j 2` : **2143 tests, OK (expected failures=5)**, 246 s ; puis en séquentiel (sans le mode rapide) `tests.test_import` 32 OK et `tests.test_fin_annee` 25 OK ; puis `--write-weights` : de nouveau 2143 tests OK (expected failures=5), 225 s, poids réécrits.
- Rapprochement : **1411** (rc50) + **708** (Fin d'année : 691 dans `test_fin_annee*`, 17 dans `test_empreinte_metier`) + **24** (nouveaux tests rc51 : 7 sauvegarde, 5 calendrier, 5 coût horaire, 4 compose, 3 répétition) = **2143**.
- Dans la copie figée sans dépôt git de `outils/preparer_release.py`, les 3 tests de `tests.test_rc51_repeter_migration` sont **ignorés** (attendu : `OK (skipped=3, expected failures=5)`).

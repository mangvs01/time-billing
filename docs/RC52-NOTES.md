# Time Billing 9.2-rc52 — notes de version (préparée, NON déployée)

rc52 = rc51 (en ligne depuis le 24/11/2026 17:16, copie figée `9.2-rc51-e53f4eb`, Fin d'année **allumé** ; `fa3370f` = `e53f4eb` + documentation seulement, aucun fichier de `app/`, `tests/`, `outils/` ni `procedure/` modifié) + la **remise « AUTRES » négative** (demande du propriétaire du 27/11/2026, commit `60abab5`) + son **impression avant la TVA** (choix du propriétaire du 28/11/2026 08:50, BILL-RC52-PREPARER).

**Base de facturation : un seul objet change, le déclencheur `credit_ops_within_note`**, réécrit automatiquement au démarrage. Aucune table, colonne, index ni autre déclencheur ne change ; **aucune ligne de données n'est modifiée** ; `fin-annee.db` n'est pas touchée. Répété sur une base fictive par `outils/repeter_migration_rc52.py` (voir « Répétition »).

## Ce qui change pour le propriétaire

1. **Une remise sur une facture.** Dans le brouillon, le champ « Montant « AUTRES » HT » accepte maintenant un montant **négatif** : c'est une remise (geste commercial), par exemple « 2 days offered » −1 300,00. Le libellé est **obligatoire** et s'imprime tel quel. La remise peut être « soumise à TVA » (elle réduit la TVA) ou « hors TVA » (la TVA reste calculée sur la prestation).
2. **Garde-fous.** Une remise ne peut pas dépasser la prestation + les lignes manuelles ; une facture à 0 ou en négatif est refusée avec un message en clair. Un nouveau contrôle avant émission (n° 16) apparaît seulement pour un brouillon avec remise.
3. **Sur le PDF, la remise s'imprime AVANT la TVA**, suivie d'une ligne « TOTAL HT », pour que la base de la TVA se lise sur la facture (choix du 28/11) :

   | Remise soumise à TVA (exemple) | | Remise hors TVA (même exemple) | |
   |---|---|---|---|
   | SOUS-TOTAL | 14 300,00 CHF | SOUS-TOTAL | 14 300,00 CHF |
   | 2 days offered | -1 300,00 CHF | 2 days offered (hors TVA) | -1 300,00 CHF |
   | TOTAL HT | 13 000,00 CHF | TOTAL HT | 13 000,00 CHF |
   | TAUX TVA | 8,10% | TAUX TVA | 8,10% |
   | TVA | 1 053,00 CHF | TVA (sur 14 300,00) | 1 158,30 CHF |
   | TOTAL | 14 053,00 CHF | TOTAL | 14 158,30 CHF |

   Remise **hors TVA** : même place, le libellé est suivi de « (hors TVA) » pour que le lecteur comprenne pourquoi la TVA n'est pas calculée sur le TOTAL HT juste au-dessus. L'écran du brouillon montre les totaux dans le même ordre.
4. **Rien ne change pour les factures sans remise** ni pour les « AUTRES » positifs : même ordre (SOUS-TOTAL, TAUX TVA, TVA, AUTRES, TOTAL), **PDF identiques à l'octet** ; les factures déjà émises gardent leur PDF figé.
5. **Le reste suit la remise** : QR-facture et suivi des paiements au total après remise ; chiffre d'affaires (prévisionnel, réel, export tableur) diminué de la remise ; grand livre Fin d'année : remise au compte **3800 Réductions** (Honoraires 3400 = prestation avant remise) ; notes de crédit d'une facture avec remise (une note totale rend exactement le total après remise).
6. **Écrans** : la seule différence visible hors brouillon est l'aide sous le champ « AUTRES » du formulaire de création (« Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture. »).

Détail complet : `docs/rapports/BILLING-AUTRES-NEGATIF.md` ; guide : `docs/GUIDE-FACTURES.md` (« Remise (geste commercial) »).

## La seule différence de structure de base

Le déclencheur `credit_ops_within_note` plafonne les remboursements et imputations d'une note de crédit. Il appliquait la TVA à « AUTRES » quel que soit son traitement ; pour une remise **hors TVA**, ce plafond tombait sous le vrai total, et une note totale n'aurait pas pu être remboursée en entier. Nouveau plafond = **le plus grand** de l'ancienne formule et de la formule exacte : **jamais plus bas qu'avant** pour une note existante, exact pour une remise.
- Réécrit au démarrage de rc52 (`DROP` + `CREATE` du seul déclencheur, `app/credit_lines.py`) ; aucune ligne de données modifiée ; un 2e démarrage ne change plus rien.
- `schema_checks` signale un ancien déclencheur qui resterait.
- Retour au code rc51 : rc51 garde le nouveau déclencheur (il contient déjà le marqueur que rc51 vérifie) ; comme il n'est jamais plus strict, rien ne casse (contrôle E4 de la répétition).

## Mise en ligne — séquence exacte (pour la personne qui gère le serveur)

Rien de ce qui suit n'a été exécuté. Chaque étape suit la procédure existante (`procedure/`, `docs/POLITIQUE-DEPLOIEMENT-PRODUCTION.md`).

**Étape 0 — commits et paquet.** Le superviseur fait les commits (liste dans `docs/rapports/BILL-RC52-PREPARER.md`), puis lance `outils/preparer_release.py <sha> rc52 --conf-precedente …/prod-rc51.conf …` sur le commit figé (suite complète verte exigée ; produit la copie figée `9.2-rc52-<sha7>` et `prod-rc52.conf`). Dans la copie figée sans dépôt git, `tests.test_rc51_repeter_migration` et `tests.test_rc52_repeter_migration` sont **ignorés** (ils ont besoin de `git archive`) : résultat attendu `OK (skipped=6, expected failures=5)`.

**Étape 1 — sauvegarde.** `procedure/20-backup.sh` (sauvegarde fraîche de `timebilling.db`) ; vérifier la dernière sauvegarde de nuit avec `verifier-sauvegarde.sh`, **facturation et Fin d'année** (`$BACKUP_BASE/fin-annee/quotidiennes/`). **Avant la mise en ligne**, noter l'empreinte du PDF d'une facture émise existante (sans remise) : la télécharger depuis l'application et garder son `sha256sum`.

**Étape 2 — fichier `.env.rc52`.** Copie du `.env` de rc51 (mode 600, ne jamais l'afficher), **avec la ligne `FIN_ANNEE_ENABLED=1` conservée**. Si `rotate-secrets.sh` est utilisé, il écrit un `.env` **sans** cette ligne : la remettre à la main, sinon Fin d'année s'éteint (sans perte de données, voir RC51-NOTES).

**Étape 3 — chaîne de mise en ligne avec `prod-rc52.conf`** (préparée par le superviseur) : `10-preflight.sh` → `30-rehearse.sh` → `40-deploy.sh` → `50-verify.sh`. Aucun changement des fichiers compose ni du script de nuit dans rc52.

**Étape 4 — contrôles après mise en ligne.**
- `/health` répond `9.2-rc52` ; `50-verify.sh` vert (effectifs et empreintes des saisies, factures, mandats, paramètres inchangés) ;
- Fin d'année toujours là (lien du menu, `/fin-annee/vue-ensemble` s'ouvre), `fin-annee.db` présente et inchangée (taille, droits `-rw-------`, propriétaire 10001) ;
- **une facture existante sans remise identique à l'octet** : retélécharger le PDF de la facture de l'étape 1 ; même `sha256sum` (les factures émises sont servies depuis leur copie figée) ;
- **un brouillon fictif avec remise** : créer un brouillon d'essai sur un mandat existant, mettre « AUTRES » à −1,00 avec le libellé « Essai remise », **ne pas l'émettre** ; vérifier l'écran (Remise « AUTRES », TOTAL HT après remise avant la TVA) et l'aperçu PDF (SOUS-TOTAL, Essai remise, TOTAL HT, TAUX TVA, TVA, TOTAL) ; puis supprimer ce brouillon d'essai (seul un brouillon non émis peut l'être ; son numéro est libéré et la suppression est tracée au journal d'audit, événement `draft_deleted`).
- Facultatif, base en lecture seule : `SELECT sql FROM sqlite_master WHERE name='credit_ops_within_note'` contient `other_vat_mode` (déclencheur réécrit).

## Retour arrière vers rc51

`procedure/90-rollback.sh` vers la copie figée `9.2-rc51-e53f4eb` (avec le `.env` de rc51, `FIN_ANNEE_ENABLED=1`). **Aucune restauration de `timebilling.db` n'est nécessaire** tant qu'aucune facture avec remise n'a été émise : le code rc51 garde le nouveau déclencheur (jamais plus strict), écrans et PDF redeviennent ceux de rc51, `fin-annee.db` n'est pas touchée (répété : contrôles E2 à E5).
**Si une facture avec remise a déjà été émise** : rc51 l'affiche avec son PDF figé (correct), mais rc51 ne sait pas traiter une remise (notes de crédit, chiffre d'affaires, grand livre) : ne pas revenir en arrière sans en parler au superviseur ; la seule alternative est la restauration de la sauvegarde de l'étape 1, qui perd tout ce qui a été saisi depuis.

## Répétition de la migration rc51 → rc52

`outils/repeter_migration_rc52.py` (test : `tests.test_rc52_repeter_migration`) : code rc51 extrait par `git archive fa3370f` (aucun checkout) dans un dossier temporaire privé, base fictive construite par rc51 (603 factures dont 600 émises et gelées, 2 720 saisies, 108 objets de schéma), redémarrée par rc51 drapeau allumé, puis un relevé UBS **fictif** importé dans `fin-annee.db` (103 lignes) ; démarrages en sous-processus, aucun conteneur, aucun port, aucun réseau.
Résultat (28/11/2026) : **25 contrôles, 0 échec → CONFORME** :
- A : bases neuves rc51 et rc52 : **un seul objet différent sur 108, le déclencheur `credit_ops_within_note`** ;
- B : rc52 sur la base rc51, drapeau allumé : un seul objet différent (le déclencheur, identique à celui d'une base neuve rc52) ; comptes de lignes des 27 tables (45 084 lignes) et empreinte métier (16 tables) identiques ; `fin-annee.db` identique (contenu et SHA-256 du fichier) ; 2e démarrage : plus rien ne change ;
- C : `/health` = 9.2-rc52 ; l'aide « AUTRES » présente une fois sur chacun des 6 écrans de l'accueil et nulle part ailleurs ; **15 écrans identiques à rc51 octet pour octet** (dont 6 de Fin d'année) une fois cette aide ramenée à son texte rc51 ; **8 PDF identiques** ; brouillon fictif avec remise imprimé SOUS-TOTAL 500,00 / Remise fictive -100,00 / TOTAL HT 400,00 / TAUX TVA 0,00% / TVA - / TOTAL 400,00 ;
- E : rc52 drapeau éteint → `/fin-annee` 404, `fin-annee.db` non touchée ; code rc51 sur les données migrées : écrans et PDF de rc51, déclencheur rc52 conservé, `fin-annee.db` identique ; base d'origine jamais modifiée.

`outils/repeter_migration_rc51.py` n'est **pas modifié** (il documente une release déjà relue) : il compare par construction le code du dépôt à rc50 ; ses 2 tests `test_conforme_code_zero` et `test_controles_essentiels_presents` sont désormais en **`expectedFailure`**, avec la raison dans `tests/test_rc51_repeter_migration.py` (version, déclencheur et aide « AUTRES » diffèrent de rc50, c'est voulu) ; son 3e test (aucune base réelle, aucun réseau) reste exigé.

**PDF sans remise, à l'octet** (`outils/pdf_sans_remise_avant_apres.py`, 15 PDF : sans « AUTRES » TVA 0 et 8,1 %, « AUTRES » positif hors TVA et soumis, « AUTRES » à 0 avec libellé, lignes manuelles + QR-facture, notes de crédit partielle et totale ; brouillons et factures émises), rc51 (`fa3370f`) contre rc52, produits le même jour : **15 identiques, 0 différence**.

## Tests

Joués le 28/11/2026 sur l'arbre de travail de `mission/billing-autres-negatif-20261127` (HEAD `60abab5` + changements de BILL-RC52-PREPARER), venv `/root/venvs/rc25-test-venv` :
- suite complète `run_tests_parallel.py -j 2` : **2199 tests, OK (expected failures=7)** — les 5 échecs attendus du projet (garde de la procédure, `test_procedure_adverse` et `test_procedure_residuel`) + les 2 de `test_rc51_repeter_migration` ;
- puis en séquentiel (comme pour rc51) `tests.test_import` + `tests.test_fin_annee` : **57 tests, OK** ;
- rapprochement : 2191 (60abab5) + 4 (impression de la remise avant la TVA : 5 tests remplacent l'ancien test de la ligne « AUTRES » négative) + 1 (`test_rc4` : dates du calendrier) + 3 (`test_rc52_repeter_migration`) = **2199**.
- `tests.test_rc4.ScreenFormat.test_french_numbers_on_screen` ne dépend plus de la date du jour (le bloc date du calendrier, ex. « 25.12 » pour Noël, est seul excusé ; tout autre nombre au format anglais reste refusé ; test de contrôle ajouté).

## Points connus, non traités
- Clavier numérique de certains téléphones (iOS) : le signe moins peut manquer dans le champ « AUTRES » ; non vérifié sur un vrai téléphone.
- Le champ réaffiche « -1300.0 » (« .0 » comme avant pour un montant positif) ; cosmétique.
- Décisions encore à confirmer par le propriétaire (voir `docs/rapports/BILLING-AUTRES-NEGATIF.md` § 9) : remise au compte 3800 ; la remise diminue le chiffre d'affaires.

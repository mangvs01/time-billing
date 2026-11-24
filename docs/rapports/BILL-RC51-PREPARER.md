# BILL-RC51-PREPARER — Time Billing 9.2-rc51 = production rc50 + Fin d'année (éteint), avec les 6 choix du propriétaire

24/11/2026, branche `campaign/billing-fusion-rc51` (fusion `40b3cfc` = rc50 `be77084` + Fin d'année `0953bc5`). Données fictives seulement ; aucune base de production, aucun conteneur, aucun déploiement, aucun `.env` de production, aucun script de `procedure/` exécuté sur le serveur, `preparer_release.py` non lancé, aucun push.

## 0. Commits : REFUSÉS — rien n'est commité

Le premier `git commit` (étape 1) a été **refusé par le système de permissions** de la session (les règles de la session interdisent tout commit). Je ne l'ai pas contourné : **tout le travail est dans l'arbre de travail, non commité**. Les étapes restent séparables fichier par fichier ; commits proposés au superviseur (dans cet ordre) :

| # | Commit proposé | Fichiers |
|---|---|---|
| 1 | `chore(billing): 9.2-rc51 — numéro de version, ancien code de la répétition = rc50 (be77084)` | `app/app.py`, `tests/test_calendrier.py`, `tests/test_rc41_stc_gem.py`, `outils/repetition_fin_annee.py` |
| 2 | `feat(procedure): copie de chaque nuit de fin-annee.db (choix n° 2 du 24/11), rien hors du serveur (choix n° 1)` | `procedure/backup-quotidien.sh`, `tests/test_rc51_sauvegarde_fin_annee.py` |
| 3 | `feat(fin-annee): calendrier sans montant d'impôt (choix n° 3 du 24/11)` | `app/fin_annee/tresorerie/calendrier.py`, `app/templates/fin_annee_tresorerie.html`, `tests/test_fin_annee_tresorerie.py`, `tests/test_rc51_calendrier_sans_montant.py` |
| 4 | `test(fin-annee): heure non facturée = 0 par défaut (choix n° 4 du 24/11), aucun code modifié` | `tests/test_rc51_cout_horaire_zero.py` |
| 5 | `feat(procedure): FIN_ANNEE_ENABLED transmis par les compose prod et staging, vide = éteint (choix n° 6)` | `procedure/docker-compose.prod.yml`, `procedure/docker-compose.staging.yml`, `tests/test_rc51_activation_compose.py` |
| 6 | `test(billing): répétition de migration rc50 -> rc51 (30 contrôles, 0 échec)` | `outils/repeter_migration_rc51.py`, `tests/test_rc51_repeter_migration.py` |
| 7 | `chore(tests): poids des tests parallèles mesurés sur rc51` | `outils/run_tests_parallel_poids.json` |
| 8 | `docs(billing): notes rc51, procédure Fin d'année à jour, captures, rapport` | `docs/RC51-NOTES.md`, `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md`, `outils/capture_rc51.py`, `outils/capture_rc51.js`, `docs/captures-rc51/`, `docs/rapports/BILL-RC51-PREPARER.md` |

(`docs/RC51-NOTES.md` et `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` décrivent plusieurs étapes à la fois : je les ai regroupés dans le dernier commit.)

## 1. Ce qui a été fait

**Étape 1 — version.** `VERSION="9.2-rc51"` ; assertions de version de `tests/test_calendrier.py` et `tests/test_rc41_stc_gem.py` (les seuls tests qui vérifient la version de la production ; `tests/test_preparer_release.py` utilise des numéros fictifs, non touché). `outils/repetition_fin_annee.py` : « ancien code » = `RC50 = "be77084"` (au lieu de `RC46 = "c1aa397"`). `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` : « drapeau absent = identique à 9.2-rc50 ». `docs/RC51-NOTES.md` (modèle RC50-NOTES).

**Choix n° 1 (copie hors du serveur)** : disque de prod-1 non chiffré (constat du superviseur) → **rien n'est ajouté à la copie distante** ; `backup-offsite.sh` intact ; écrit dans les notes et la procédure ; un test vérifie que ni `backup-offsite.sh`, ni sa conf d'exemple, ni le cron, ni `verifier-sauvegarde.sh` ne parlent de `fin-annee`.

**Choix n° 2 (copie de chaque nuit)** : `procedure/backup-quotidien.sh` — après la copie de facturation (inchangée, vérifiée d'abord, `OK=1`), si `/data/fin-annee.db` existe : sauvegarde en ligne (source ouverte en lecture seule) vers `/data/.backup-fin-auto.db`, `integrity_check` + `foreign_key_check`, `docker cp` vers `$BACKUP_BASE/fin-annee/quotidiennes/fin-annee-<horodatage>.db` (600, dossiers 700), `SHA256SUMS` propre, copie mensuelle le 1er, rétention 30/12, contrôle de l'ensemble des empreintes. Fichier absent : message « rien à copier », aucun dossier créé. Échec de cette partie : sortie en erreur, sauvegarde de facturation du jour conservée, fichiers temporaires supprimés (piège de sortie étendu). Dossier à part : `00-prerequis-bascule.sh`, `verifier-sauvegarde.sh`, le cron et `backup-offsite.sh` ne lisent que `quotidiennes/timebilling-*.db`. **Le script est sous garde d'empreintes : il devra être ré-approuvé sur le serveur, sinon toute la copie de nuit est bloquée** (écrit en gras dans `RC51-NOTES.md`, étape 3, et testé).
Test `tests.test_rc51_sauvegarde_fin_annee` (7 tests) : le VRAI script, copié dans un dossier temporaire avec la garde et un fichier d'approbation de test, est joué avec un faux `docker` qui exécute réellement le code Python du script sur un dossier de données jetable : sans fichier ; copie fidèle (contenu identique, droits, empreintes, rien dans `quotidiennes/`, temporaires supprimés) ; rétention 35 → 30 et 14 → 12 ; copie mensuelle (faux `date` qui répond « 01 ») ; fichier illisible et clé étrangère orpheline → échec, facturation conservée ; rien hors du serveur ; script modifié non ré-approuvé → bloqué. Les 66 tests existants de la garde (`test_procedure_guard`, `_conf`, `_adverse`, `_residuel`) restent verts.

**Choix n° 3 (calendrier : seulement la date)** : `app/fin_annee/tresorerie/calendrier.py` — le texte d'une échéance (acompte, solde, 3e pilier) devient « Montant : sur la page Trésorerie de Fin d'année (le calendrier ne montre que la date). Date saisie sur la page Trésorerie (Fin d'année). », le même que le montant soit saisi ou non, sans « payé depuis le compte » ; intitulé, libellé saisi et date inchangés ; la déclaration garde son texte. Page Trésorerie : « Les dates apparaissent aussi dans le calendrier, **sans les montants** (ils restent sur cette page) ». Test `tests.test_rc51_calendrier_sans_montant` (5 tests, montants inhabituels 3 217,45 et 7 093,10, lignes ICS dépliées) : événements, page `/calendrier` (3 mois), fichier `/calendrier.ics`, flux d'abonnement public, écran Trésorerie qui garde les montants. **Contre-épreuve** : avec l'ancien `calendrier.py` chargé en mémoire, 3 des 5 tests échouent (événements, page, ICS) — le test voit bien l'ancien défaut. `tests/test_fin_annee_tresorerie.py` : 2 assertions adaptées (le montant n'est plus attendu dans le texte).

**Choix n° 4 (heure non facturée = zéro)** : **déjà 0 par défaut** (`grandlivre.service.cout_horaire` ; aucune migration, aucun code ne pose d'autre valeur) → **aucun code modifié**. Test `tests.test_rc51_cout_horaire_zero` (5 tests) sans jamais régler la valeur : base neuve, première ouverture des 5 écrans par l'application, grand livre avec 40 h non facturées (valeur de vente 3 250 CHF) → 0 au bilan, aucune écriture de travaux en cours, compte 1280 à 0 ; écran (« 0,00 CHF par heure … = 0,00 CHF (compte 1280) », champ vide, indication « 0 ») ; seul l'écran appelle `regler_cout_horaire`.

**Choix n° 5 (fiduciaire : pas maintenant)** : rien à coder ; les mentions « à vérifier » restent (visibles sur la capture Impôt).

**Choix n° 6 (allumage)** : `FIN_ANNEE_ENABLED: ${FIN_ANNEE_ENABLED:-}` ajouté au bloc `environment:` de `procedure/docker-compose.prod.yml` et `…staging.yml` (à côté des drapeaux de rc49) ; le `docker-compose.yml` de développement et le `Dockerfile` n'en parlent pas (contrôle B4 de la répétition rc50 inchangé). Test `tests.test_rc51_activation_compose` (4 tests) : ligne unique dans le bloc du service, pas de `FIN_ANNEE_DB_PATH` (la base reste dans le volume `./data:/data`), interpolation « absent / vide / 0 / non → éteint, 1 → allumé », aucun fichier du dépôt n'allume le module, valeur vide → 404 et aucun fichier créé. **Séquence exacte** (sauvegarde ; mise en ligne rc51 éteint avec contrôles /fin-annee → 404, aucun `fin-annee.db`, factures identiques ; installation et ré-approbation de la copie de nuit ; allumage par `FIN_ANNEE_ENABLED=1` dans le `.env` ; premier relevé UBS d'un seul mois comme test ; retour arrière = éteindre) : `docs/RC51-NOTES.md`, section « Mise en ligne puis allumage ». Constat utile ajouté : `rotate-secrets.sh` régénère le `.env` sans la ligne à chaque mise à jour.

## 2. Contrôles (chiffres exacts)

| Contrôle | Résultat |
|---|---|
| a) `test_empreinte_metier` / `test_bmdp1_mot_de_passe` / `test_calendrier` / `test_fin_annee_mobile` | 27 / 34 / 61 / 6 tests, OK (128) |
| b) tous `test_fin_annee*` + `recette_fin_annee*` (séquentiel, 2 lots) | 366 + 325 = **691 tests, OK** |
| c) suite complète `run_tests_parallel.py -j 2` | **2143 tests, OK (expected failures=5)**, 246,4 s |
| c) séquentiel sans mode rapide : `test_import`, `test_fin_annee` | 32 OK, 25 OK |
| `--write-weights` (2e suite complète) | 2143 tests, OK (expected failures=5), 225,2 s ; poids réécrits |
| Rapprochement | 1411 (rc50) + 708 (Fin d'année : 691 + 17 dans `test_empreinte_metier`) + 24 (rc51) = **2143** |

Aucun échec, aucune erreur, à aucun moment après correction de mes propres tests (deux erreurs de ma part en cours de route, corrigées avant les contrôles : formats d'affichage attendus, et un identifiant haché de l'ICS qui contenait « 7093 » par hasard — les chiffres nus ne sont plus cherchés que dans les textes affichés).

## 3. Répétition de migration rc50 → rc51 (étape 4)

Nouvel outil `outils/repeter_migration_rc51.py` (celui de `c9247d7`, `repeter_migration_rc50.py`, ne compare pas au code rc50 : je l'ai gardé tel quel et vert). Code rc50 extrait par `git archive be77084 app` dans un dossier temporaire privé (0700, hors dépôt, supprimé à la fin), base construite par rc50 puis remplie de données inventées (603 factures dont 600 émises gelées, 2 720 saisies), démarrages en sous-processus, client de test Flask : aucun port, aucun conteneur, aucun réseau. **30 contrôles, 0 échec, CONFORME** :
- **aucune différence de schéma** de la base de facturation (base neuve rc50 = base neuve rc51, 108 objets ; base rc50 remplie identique après démarrage rc51) ; comptes de lignes (27 tables, 45 080 lignes) et empreinte métier identiques ;
- drapeau absent : 404 partout (anonyme et connecté), **aucun `fin-annee.db`**, mêmes 9 écrans et mêmes 8 PDF (5 factures émises, 3 brouillons) que rc50, à la version, au nonce et aux dates internes du PDF près ;
- drapeau allumé : **`fin-annee.db` créée et migrée au démarrage** (v8, 0600, schéma = migration neuve), facturation inchangée, Vue d'ensemble 200, PDF identiques ;
- retour : drapeau éteint (404, fichier non touché) ; code rc50 sur les mêmes données avec `fin-annee.db` présent et le drapeau posé (404, pages et PDF de rc50, fichier non touché).
Test `tests.test_rc51_repeter_migration` (3 tests, ~23 s) ; **ignoré** si la suite tourne hors d'un dépôt git qui contient `be77084` (copie figée de `preparer_release.py`).

## 4. Captures (étape 5) — `docs/captures-rc51/`

Outil `outils/capture_rc51.py` + `.js` : données inventées préparées d'abord (factures F2/F4, relevé F3 importé et classé, ouverture, taux 11,5 % / 0,5 ‰, échéances 3 217,45 et 7 093,10, coût horaire **non réglé**), puis **une instance de test sur 127.0.0.1:8765 seulement** (refus si le port est pris), processus à part, date figée au 18/11/2026, **arrêtée par son PID** (SIGTERM ; vérifié : plus aucune écoute sur 8765, seules des connexions TIME-WAIT juste après l'arrêt). Drapeau ALLUMÉ, thème sombre, Chromium. Relevés texte : `390-releve.json`, `1280-releve.json` (statut 200 et aucun débordement horizontal, 0 px, sur les 5 écrans mesurés, aux deux largeurs). Ce que j'ai lu sur chaque capture :

| Capture | Constat |
|---|---|
| `390-1-menu-plus` | Menu « Plus » ouvert au-dessus de la barre du bas : Calendrier, **Fin d'année**, Édition des factures, Import historique, Paramètres & sauvegardes, **Mot de passe**, Thème sombre, Déconnexion. Les deux liens sont présents, rien ne déborde. |
| `1280-1-menu-barre-laterale` | Barre latérale : Tableau de bord … Calendrier, **Fin d'année** (pictogramme), puis Import historique, Paramètres & sauvegardes, Déconnexion. Pas de bouton « Plus » à cette largeur (normal, relevé : `bouton_plus_visible: false`) ; « Mot de passe » n'est pas affiché dans la barre latérale du bureau (il est dans le menu « Plus », présent dans la page mais caché à cette largeur), il est ici : |
| `1280-1b-parametres-mot-de-passe` | Paramètres, section « Accès à l'application » : bouton « Changer mon mot de passe » (c'est là que rc48 l'a mis au bureau). |
| `390/1280-2-vue-ensemble` | Bénéfice avant impôt 23 039,34 CHF (réel 17 706,00 + prévu 5 333,34), impôt estimé 3 860,72, après impôt 19 178,62, réserve 3 860,72 ; compte UBS 38 724,00 au 31.10, 56 373,22 (normal) / 53 526,55 (prudent) au 31.12, point bas 38 559,00 le 15.11 ; trois « À regarder » ; bandeau rouge « projection, pas une taxation ». Le prévu ne contient **aucun travail en cours** (coût horaire 0, choix 4). |
| `390/1280-3-grand-livre` (+ `390-3a`, `3b`, `3c`) | Contrôles OK (partie double, 38 écritures ; actif = passif ; compte UBS = relevé). Résultat : 3400 Honoraires 25 983,34, 3800 −500, charges, 8900 Impôts −3 860,72, bénéfice avant impôt 23 039,34, après impôt 19 178,62. **Bilan** : total actif = total passif = 73 039,34 CHF (réel 67 706,00 + prévu 5 333,34), « Contrôle OK ». Section 5 : 40,00 h non facturées, valeur de vente 3 250,00 CHF « à titre d'information seulement », **au coût : 0,00 CHF par heure … = 0,00 CHF (compte 1280)**, champ « Coût horaire » vide avec l'indication 0. |
| `390/1280-4-impot` (+ `390-4a`) | Impôt estimé 3 860,72 (fédéral 1 630,18 à 8,5 % « à vérifier », Genève bénéfice 2 205,54 à 11,5 %, capital 25,00 à 0,5 ‰) ; acomptes 0,00 ; badges [S]/[E] ; tableau des données fiscales toutes « à vérifier » / « à saisir » et liste « À faire confirmer par votre fiduciaire » (choix 5 : rien de retiré). |
| `390/1280-5-tresorerie` (+ `390-5a`) | Solde 38 724,00 au 31.10, 58 246,62 (normal) / 53 961,62 (prudent) au 28.02.2027, courbe, mois par mois. Section 4 : phrase « Les dates apparaissent aussi dans le calendrier, **sans les montants** (ils restent sur cette page) » ; tableau : 15.12.2026 acompte **3 217,45 CHF** saisi ; 31.12.2026 3e pilier **7 093,10 CHF** saisi ; 31.01.2027 solde 643,27 CHF estimé ; 30.06.2027 déclaration « — ». |
| `390/1280-6-calendrier` (+ `390-6a`) | Décembre 2026 : pastilles le 15 et le 31 ; « 30 prochains jours » : 15.12 « Acompte d'impôt à payer » ; liste du mois : 15.12 « Acompte d'impôt à payer — Acompte provisionnel fictif n° 1 — Montant : sur la page Trésorerie de Fin d'année (le calendrier ne montre que la date)… », 31.12 « Versement au 3e pilier A prévu » même texte. **Aucun montant** (le relevé texte le confirme : `montant_visible: false`). |

Défaut de forme des seules captures pleine page à 390 px : la barre du bas, fixe, est dessinée une fois au niveau du premier écran (par exemple au milieu de la Vue d'ensemble, sur le bouton « Afficher ») — c'est un effet connu de la capture « page entière », pas de la page ; les agrandissements `390-3a … 6a` masquent cette barre pour la lecture (leur bandeau du haut est donc vide). Sur la capture Impôt, « Saisi le 24.11.2026 » est la vraie date d'enregistrement des taux (seule la date utilisée par les calculs est figée au 18/11).

## 5. Ce qui n'a PAS été vérifié

- **Aucun commit** (refusé, voir § 0) ; `outils/preparer_release.py` non lancé (réservé au superviseur).
- Rien sur Docker ni sur le serveur : propagation réelle de `FIN_ANNEE_ENABLED` par `docker compose`, droits du volume `/data` (uid 10001), image, `40-deploy.sh` / `50-verify.sh` / `90-rollback.sh`, cron réel, ré-approbation réelle du script de nuit, disque du serveur.
- `procedure/backup-quotidien.sh` n'a tourné qu'avec un faux `docker` (le code Python du script, lui, a vraiment tourné sur des bases SQLite fictives) ; jamais dans le vrai conteneur.
- `outils/repetition_fin_annee.py` (répétition complète avec gunicorn) **n'a pas été relancé** avec rc50 comme ancien code : il ouvre des ports locaux au hasard, alors que seul le port 8765 était autorisé. Le même contrôle « ancien code rc50 sur les données » est fait sans port par `repeter_migration_rc51.py` (E3-E5).
- Captures : Chromium seulement, thème sombre seulement, deux largeurs ; pas de vrai téléphone ; pas de vrai relevé UBS ; exactitude fiscale non relue (choix 5).

## 6. Points ouverts

1. **Libellé d'une échéance** : il est repris tel quel dans le calendrier (c'est l'intitulé choisi par le propriétaire). S'il y tape un montant, le montant apparaîtra. Écrit dans `RC51-NOTES.md` ; à dire au propriétaire, ou à filtrer si on le souhaite (décision ci-dessous).
2. **`rotate-secrets.sh` efface les drapeaux** (`FIN_ANNEE_ENABLED`, comme ceux de rc49) à chaque mise à jour : à remettre à la main après chaque redéploiement.
3. **Copie de nuit** : un échec de la partie Fin d'année fait sortir le script en erreur, mais le cron ne prévient personne (déjà vrai pour la facturation, `cron-sauvegarde.example`).
4. Hors de mon périmètre (fichiers hors du dépôt) : je n'ai pas touché à la page « Mes actions » ; la tâche n° 465 du propriétaire reste à clore par le superviseur.

## 7. Décisions à faire valider (superviseur)

1. Faire les 8 commits proposés au § 0 (ou autoriser l'agent à les faire).
2. Libellé d'échéance dans le calendrier : le garder tel quel (recommandé : c'est le texte du propriétaire, on l'en avertit) ou retirer tout nombre du libellé côté calendrier.
3. `rotate-secrets.sh` : le laisser tel quel (recommandé pour rc51 : script de production, hors de la mission) ou, dans une version suivante, lui faire recopier les lignes de drapeaux de l'ancien `.env`.
4. Copie de nuit : garder « échec Fin d'année = script en erreur » (recommandé : un échec silencieux laisserait croire que les relevés sont sauvegardés).

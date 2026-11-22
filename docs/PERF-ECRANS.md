# Tenue des écrans de facturation sur une base fictive chargée — BILL-PERF (20/11/2026, base 9.2-rc48 = 0ff19d1)

**Résultat en une phrase.** Sur une base fictive de 30 clients, 120 mandats, 3 000 saisies, 600 factures, 80 avoirs et 3 ans d'historique, **les écrans qui portent tous les onglets (tableau de bord, saisie, mandats, factures, paramètres) mettaient 0,5 à 0,7 s de calcul (1,1 à 1,4 s de temps de réponse sur ce serveur partagé) ; ils en mettent 0,23 à 0,29 s de calcul (0,32 à 0,46 s de temps de réponse au mieux)** ; la page de confirmation d'émission passe de 180 à 15 ms, le calendrier de 74 à 35 ms, l'émission d'une facture (contrôles + rendu du PDF + figeage) de ≈ 250 à ≈ 85 ms de calcul. Pour cela : **3 index** (additifs) et **une mémoïsation de 7 fonctions d'affichage** ; rien d'autre. **Aucun résultat n'a changé** : mêmes tables métier, mêmes réponses (30 écrans, octet pour octet une fois le jeton aléatoire de sécurité neutralisé), mêmes PDF figés et mêmes numéros après l'émission de trois brouillons (§ 6). **Il reste deux exports de plus de 500 ms qu'on n'a pas touchés** (l'archive ZIP des documents émis et le classeur Excel : 1,4 à 1,5 s de calcul, dû à la compression et à la bibliothèque Excel, pas à la base ; § 5) et **les 7 576 requêtes SQL de la page d'accueil n'ont pas été supprimées** (elles ne coûtent plus que 0,14 s ; § 7).

## 1. Ce qui a été mesuré, et avec quoi

- **Base** : générée par `outils/generer_base_perf.py` (déterministe, graine 20261120), **aucune donnée réelle** : « Client 07 », « Mandat 07-3 (fictif) », montants et dates tirés d'une graine fixe. Composition réellement obtenue (code de 0ff19d1, sans les index) :

| Objet | Nombre |
|---|---|
| Clients / mandats | 30 / 120 (début échelonné de nov. 2023 à avr. 2024, durée prévue 36 mois) |
| Saisies | 3 000 (de 2 à 8 h, nov. 2023 → sept. 2026) |
| Factures | 600 : **570 émises** (PDF figé, annexe, instantané : 8 250 lignes d'annexe) + **30 brouillons** |
| Avoirs | 80 : **72 émis** (dont **39 remboursés**) + **8 brouillons** |
| Journal d'audit | 2 086 lignes ; base de 48,7 Mo |

  Les mandats, les factures (création, émission, PDF figé) et les avoirs (création, émission, remboursement) passent **par l'application elle-même** (client de test Flask : mêmes routes, mêmes contrôles que l'utilisateur) ; seules les saisies sont insérées en SQL (la requête de la route `/entry`, 3 000 formulaires n'apporteraient rien). L'horloge de l'application est figée pendant la génération sur le jour de chaque émission (factures émises « le jour dit », sans antidatage) et les PDF sont produits sans date ni identifiant aléatoire (`reportlab.rl_config.invariant=1`, **pendant la génération seulement**). Génération : 3 à 5 minutes. **Déterminisme** : deux générations donnent les mêmes lignes dans toutes les tables métier, PDF figés compris (test `tests.test_perf_ecrans.Generation`, à petite échelle) ; seules diffèrent les colonnes d'horodatage que SQLite remplit avec l'horloge de la machine (`created_at`, `updated_at`) — celle des avoirs, qui est figée dans leur PDF, est fixée par le générateur.
- **Écrans** : 30 adresses (tableau § 4), choisies parmi celles de la barre de navigation et des pages de détail : tableau de bord, saisie, liste des saisies (4 variantes), mandats, fiche d'un mandat, adresses, registre historique, édition des factures, factures et brouillons, éditeur et confirmation d'émission d'un brouillon, PDF d'une facture émise (copie figée) et d'un brouillon (rendu à la demande), page d'avoir, détail et PDF d'un avoir émis et d'un brouillon, calendrier (2 mois + `.ics`), paramètres, import historique, mot de passe, trois exports.
- **Mesure** (`outils/mesurer_ecrans.py`) : le **temps de réponse serveur** est celui de l'appel de la route au corps de la réponse (client de test : ni réseau, ni navigateur) ; le **temps de calcul (CPU)** est le temps processeur du processus pendant la requête ; les **requêtes SQL** sont comptées, avec le temps passé dans SQLite, par un passage instrumenté à part (la mesure du temps se fait sans instrumentation). 7 passages par écran (+ 1 passage « à froid » écarté). La base source n'est jamais ouverte en écriture : l'application tourne sur une copie jetable. Horloge figée au 20/11/2026 pour que deux passages donnent les mêmes réponses.
- **Machine** : 2 cœurs **partagés avec d'autres sessions** (charge moyenne 5 à 7 pendant toutes les mesures). Le temps de réponse est donc gonflé de façon variable : le tableau donne sa **médiane et, entre parenthèses, le meilleur passage** ; **la colonne la plus fiable est le temps de calcul (CPU)**, que la charge perturbe peu. Sur un serveur au repos, le temps de réponse est proche du meilleur passage.

## 2. Ce qui dépassait 500 ms, et pourquoi

1. **Les écrans « tout-en-un » (`/` et ses sept onglets : 0,5 à 0,7 s de calcul, 7 576 requêtes SQL).** Chaque onglet est la même page qui calcule les six autres : 120 mandats × (position du contrat, prévisionnel, alertes du calendrier) + 600 factures × (avoirs, compensations, lignes, historique de date). Trois causes mesurées :
   - `SELECT … FROM entries WHERE project_id=?` (somme des heures, première date) **sans index** : parcours complet des 3 000 saisies, ≈ 360 fois par chargement ;
   - `… FROM invoices WHERE project_id=? [AND status=?]` (factures du mandat, dernière période émise) **sans index** : parcours des 600 factures ;
   - la recherche des **écarts post-facturation** (`variance_candidates`) relisait **tout le journal d'audit pour chaque facture émise** (570 × 2 086 lignes, JSON décodé) : 180 à 220 ms à elle seule, et la même requête fait **la page de confirmation d'émission** (180 ms de calcul pour une page de 66 requêtes) et chaque émission.
2. **Le temps d'affichage de ces pages** : 40 à 50 % du calcul restant est le moteur de gabarits (600 factures × 3 onglets × ~40 valeurs formatées). Une partie est du formatage répété à l'identique (mêmes montants, mêmes dates affichés dans trois onglets) : mémoïsé (§ 3).
3. **Les deux exports** (archive ZIP, classeur Excel) : § 5.

## 3. Ce qui a été changé (et rien d'autre)

| Fichier | Changement |
|---|---|
| `app/app.py` | `PERF_INDEXES` + `ensure_perf_indexes(c)` appelée par `init()` après `ensure_number_index` : `CREATE INDEX IF NOT EXISTS` **idx_entries_project_date** (`entries(project_id, work_date)`), **idx_invoices_project_status** (`invoices(project_id, status, period_to)`), **idx_audit_event** (`audit(event)`). Idempotent ; aucune donnée, colonne ni requête modifiée (le planificateur SQLite est libre de les ignorer). |
| `app/billing_rules.py` | `memo()` : cache de résultats (`functools.lru_cache(8192, typed=True)`) autour de **fonctions d'affichage pures** — `fr_num`, `fr_g`, `to_zurich`, `fr_ts` — et, dans `app/app.py`, `ts_html`, `fr_exact`, `fr_days2` (décorateur `@rules.memo`). `typed=True` distingue `1`, `1.0` et `Decimal('1')` ; un argument non hashable est calculé sans cache ; une exception n'est jamais mémorisée. Aucune de ces fonctions ne lit l'horloge, la base ni un réglage. |
| `outils/generer_base_perf.py`, `outils/mesurer_ecrans.py`, `tests/test_perf_ecrans.py` | Nouveaux : générateur, mesure (+ comparaison avant/après), 16 tests. |

Index **essayés puis écartés** : `credit_notes(invoice_id, status)` et `credit_operations(reverses_id)` — gain nul à cette échelle (80 avoirs, 39 opérations) ; à reconsidérer si ces tables grossissent beaucoup.

## 4. Tableau avant / après

Colonnes : **temps de réponse serveur en ms, médiane (meilleur passage)** · **calcul CPU en ms** · **requêtes SQL**. « Avant » = code de 0ff19d1 sur la base sans index ; « après » = code modifié sur la même base (les index sont créés au démarrage par `init()`). Les 7 onglets de la page d'accueil sont la même page : leurs chiffres sont voisins par construction.

| Écran | Avant : réponse (mini) | CPU | SQL | Après : réponse (mini) | CPU | SQL | Réponse |
|---|---|---|---|---|---|---|---|
| **Tableau de bord** | | | | | | | |
| Tableau de bord | 1127 (605) | **560** | 7576 | 520 (447) | **271** | 7576 | identique |
| **Saisie** | | | | | | | |
| Saisie des heures (formulaire + 15 dernières) | 1122 (911) | **561** | 7576 | 625 (409) | **263** | 7576 | identique |
| Liste des saisies (page 1) | 63 (41) | **45** | 642 | 88 (41) | **44** | 642 | identique |
| Liste des saisies (page 30) | 177 (61) | **66** | 904 | 133 (86) | **60** | 904 | identique |
| Liste des saisies filtrée sur un mandat | 31 (16) | **15** | 33 | 33 (25) | **13** | 33 | identique |
| Liste des saisies, recherche de texte | 106 (86) | **54** | 774 | 128 (65) | **62** | 774 | identique |
| **Mandats** | | | | | | | |
| Mandats et prévisionnel | 1376 (914) | **617** | 7576 | 616 (459) | **288** | 7576 | identique |
| Fiche d'un mandat | 5 (4) | **5** | 6 | 7 (5) | **5** | 6 | identique |
| Adresses de facturation | 15 (7) | **6** | 7 | 15 (9) | **9** | 7 | identique |
| Registre des factures historiques | 6 (5) | **5** | 8 | 5 (4) | **5** | 8 | identique |
| **Factures** | | | | | | | |
| Édition des factures | 1305 (972) | **528** | 7576 | 560 (440) | **276** | 7576 | identique |
| Factures et brouillons | 1121 (874) | **543** | 7576 | 970 (317) | **253** | 7576 | identique |
| **Une facture** | | | | | | | |
| Éditeur d'un brouillon | 31 (20) | **15** | 19 | 28 (16) | **16** | 19 | identique |
| Confirmation d'émission d'un brouillon | 392 (284) | **180** | 66 | 31 (26) | **15** | 66 | identique |
| PDF d'une facture émise (copie figée) | 7 (4) | **3** | 5 | 7 (7) | **4** | 5 | identique |
| PDF d'un brouillon (rendu à la demande) | 116 (99) | **53** | 82 | 114 (65) | **55** | 82 | identique |
| Page « créer un avoir » d'une facture émise | 19 (13) | **9** | 15 | 15 (5) | **7** | 15 | identique |
| **Avoirs** | | | | | | | |
| Détail d'un avoir émis | 18 (11) | **7** | 25 | 6 (5) | **6** | 25 | identique |
| PDF d'un avoir émis (copie figée) | 7 (5) | **3** | 5 | 3 (2) | **3** | 5 | identique |
| Détail d'un brouillon d'avoir | 43 (15) | **8** | 18 | 16 (8) | **6** | 18 | identique |
| PDF d'un brouillon d'avoir (rendu à la demande) | 26 (18) | **12** | 7 | 26 (22) | **12** | 7 | identique |
| **Calendrier** | | | | | | | |
| Calendrier (mois courant) | 148 (115) | **74** | 1093 | 78 (67) | **35** | 1093 | identique |
| Calendrier (mois de la dernière saisie) | 165 (124) | **68** | 1093 | 96 (69) | **38** | 1093 | identique |
| Calendrier : fichier .ics | 26 (23) | **11** | 6 | 27 (12) | **13** | 6 | identique |
| **Paramètres** | | | | | | | |
| Paramètres et sauvegardes | 1099 (905) | **520** | 7576 | 495 (329) | **225** | 7576 | identique |
| Import historique | 1368 (962) | **696** | 7576 | 455 (364) | **231** | 7576 | identique |
| Changer le mot de passe | 8 (4) | **4** | 4 | 7 (3) | **4** | 4 | identique |
| **Exports** | | | | | | | |
| Export des saisies (.csv) | 264 (110) | **52** | 6 | 106 (69) | **50** | 6 | identique |
| Archive ZIP de tous les documents émis | 2632 (1659) | **1382** | 1291 | 2988 (2759) | **1379** | 1291 | identique |
| Classeur Excel (.xlsx) | 3904 (2903) | **2214** | 11 | 3272 (2198) | **1545** | 11 | identique |

Émission d'un brouillon (POST `/issue` : contrôles, numéro, rendu du PDF, figeage, journal), trois brouillons, chacun sur la base de départ + les précédents :

| | Avant : réponse | CPU | SQL (ms) | Après : réponse | CPU | SQL (ms) |
|---|---|---|---|---|---|---|
| brouillon 498 | 476 | 251 | 184 | 186 | 82 | 21 |
| brouillon 500 | 323 | 204 | 154 | 229 | 92 | 20 |
| brouillon 515 | 693 | 297 | 234 | 146 | 81 | 16 |

**Génération d'un PDF** : rendu seul d'une facture (`pdf_layout.render_invoice`, 83 Ko) ≈ **47 ms de calcul** avant comme après (inchangé : 40 à 55 ms) ; PDF d'un brouillon par la page (rendu + lecture de 82 requêtes) ≈ 55 ms de calcul ; PDF d'une facture ou d'un avoir **émis** = lecture de la copie figée, 3 à 4 ms. **Aucun PDF n'est lent.** L'émission d'une facture est dominée, avant, par la recherche des écarts post-facturation (≈ 180 ms de SQL), qui a disparu.

Premier passage après démarrage (« à froid », compilation du gabarit de 1 Mo comprise) : tableau de bord ≈ 1,6 s avant comme après (une fois par processus, indépendant des index) ; l'onglet suivant, ≈ 0,5 s après contre 1,3 s avant.

## 5. Ce qui dépasse encore 500 ms, et pourquoi on n'y a pas touché

| Écran | Calcul | Cause mesurée | Pourquoi laissé tel quel |
|---|---|---|---|
| Archive ZIP de tous les documents émis | ≈ 1,4 s (réponse 2,6 à 3 s ; 38,5 Mo) | **Compression** (zlib/deflate) de 570 PDF de facture (65 à 85 Ko) et 72 PDF d'avoir (≈ 26 Ko), soit 38 Mo : ≈ 70 % du calcul (profil) ; hachage SHA-256 ≈ 7 % ; SQL : 70 ms | Export comptable occasionnel. Réduire le temps = changer le niveau de compression ou stocker sans compresser : mêmes fichiers dedans, **mais un ZIP différent octet pour octet** — à valider. |
| Classeur Excel (`.xlsx`) | ≈ 1,5 s (réponse 3,3 s) | **openpyxl** écrit 38 feuilles / 46 000 cellules ; SQL : 30 ms | Export manuel occasionnel, bibliothèque externe ; le mode « écriture seule » changerait la mise en forme. Non touché. |

## 6. Preuves que rien n'a changé

- **30 écrans : réponse identique avant/après** (`mesurer_ecrans.py --comparer` : empreinte SHA-256 du corps, jetons aléatoires de sécurité neutralisés ; PDF comparés avec leurs dates/identifiants neutralisés, classeur et ZIP comparés fichier par fichier) — 0 écran à réponse différente.
- **Tables métier identiques** (empreinte `outils/empreinte_metier.py`, 16 tables, hors repères de rappel écrits par la connexion) : base de départ = base après les 30 écrans, avant comme après (les pages ne modifient rien).
- **Après l'émission de trois brouillons** : mêmes numéros (2026-138, 2026-140, 2026-155), mêmes dates, **mêmes empreintes SHA-256 des PDF figés** et mêmes tables métier, avant et après.
- **Un index ne change aucun résultat** : test `tests.test_perf_ecrans.Index` — mêmes pages, octet pour octet, avec puis sans les index ; une base ancienne sans index les reçoit au démarrage sans qu'une ligne change.
- **Mémoïsation** : test `tests.test_perf_ecrans.Memo` — résultat identique à la fonction d'origine pour 26 valeurs (nuls, vides, entiers, flottants, `Decimal`, textes, dates, changements d'heure, valeurs non hashables, erreurs).
- **Suite complète** : `outils/run_tests_parallel.py`, **73 modules, 1 304 tests, OK (5 échecs attendus, les mêmes qu'avant)**, lancée en deux moitiés (571 + 733 tests ; une seule passe aurait dépassé le délai de 10 minutes de l'outil sur ce serveur chargé).

## 7. Ce qui n'a pas été fait (à décider)

1. **Mise en production des 3 index** : `init()` les crée au premier démarrage du code modifié, sur la base vivante (création d'un index : quelques millisecondes sur la taille actuelle ; verrou d'écriture très bref). Je ne l'ai pas fait (interdit) et la procédure de déploiement (`repeter_migration_rc48.py`) montrera 3 objets de plus. **À valider avec le prochain paquet.**
2. **Les 7 576 requêtes de la page d'accueil** (N+1 : 600 factures × ~6 requêtes, 120 mandats × ~9) restent : elles coûtent 0,12 à 0,23 s de SQL, plus rien d'alarmant. Les remplacer par des requêtes groupées (avoirs, lignes et compensations par facture) toucherait `credit_service`, `billing_rules` et `app.index` pour ≈ 0,05 à 0,1 s de gain : non fait, le risque de changer un résultat l'emporte. À reprendre si la base grossit 5 à 10 fois.
3. **Le gabarit** : l'onglet affiché n'est pas le seul calculé (les 7 onglets sont rendus à chaque chargement). Ne rendre que l'onglet demandé changerait le HTML : hors mission (« sans changer aucun résultat »).
4. **Les deux exports** (§ 5).

## 8. Reproduire

```
# base fictive (≈ 4 min) avec le code d'un commit, hors du dépôt
git archive 0ff19d1 | tar -x -C /tmp/avant-code
/root/venvs/rc25-test-venv/bin/python -I outils/generer_base_perf.py --out /tmp/perf/base --code /tmp/avant-code [--echelle 1.0] [--graine 20261120]
# mesure avant / après (≈ 3 min chacune), puis comparaison
/root/venvs/rc25-test-venv/bin/python -I outils/mesurer_ecrans.py --db /tmp/perf/base/timebilling.db --code /tmp/avant-code --json /tmp/perf/avant.json --repet 7
/root/venvs/rc25-test-venv/bin/python -I outils/mesurer_ecrans.py --db /tmp/perf/base/timebilling.db --code <dépôt> --json /tmp/perf/apres.json --repet 7
/root/venvs/rc25-test-venv/bin/python -I outils/mesurer_ecrans.py --comparer /tmp/perf/avant.json /tmp/perf/apres.json
```
Les sorties vont hors du dépôt, dans un dossier neuf (les outils refusent un dossier dans le dépôt, sous `/opt` ou `/data`). `--seulement TEXTE` ne mesure que les écrans dont le libellé ou l'adresse contient le texte ; `--date` change le jour figé. Rien n'est écrit dans `/opt/time-billing-v9`.

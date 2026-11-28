# BILLING-AUTRES-NEGATIF — remise (montant « AUTRES » négatif) sur une facture

Demande du propriétaire (27.11.2026) : « on doit pouvoir mettre des montants en négatif ». Exemple : 22 jours × 650,00 CHF = 14 300,00 CHF, « AUTRES » −1 300,00 « 2 days offered »,
soumis à TVA → total HT après remise 13 000,00 CHF.

Branche `mission/billing-autres-negatif-20261127`, base `fa3370f` (Time Billing 9.2-rc51, non déployée ; production en rc50). **Rien n'est commité, rien n'est déployé.**
Jeux fictifs uniquement, bases jetables (créées par `init()` dans le dossier temporaire du lanceur isolé). Ni la production, ni la vraie base, ni les sauvegardes n'ont été touchées.

## 1. Ce qui a été fait

| Point de la demande | Ce qui change |
|---|---|
| Saisie | Le champ « Montant « AUTRES » HT » accepte un montant négatif (virgule ou point). Un seul signe moins devant le nombre ; parenthèses, signe moins typographique (−, –) et signe à la fin sont refusés avec une explication simple. L'ancien refus « ne peut pas être négatif (… note de crédit) » a disparu. Aide sous le champ : « Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture. » (écran du brouillon et formulaire de création). |
| Limites | Une remise ne peut pas dépasser la prestation + les lignes manuelles (SOUS-TOTAL) ; une remise « soumise à TVA » ne peut pas dépasser la base TVA qu'elle réduit (la TVA n'est jamais négative) ; un total HT ou TTC nul ou négatif reste refusé : « le total de la facture serait nul ou négatif (…) : une facture doit être d'un montant positif. Réduire la remise « AUTRES » (montant négatif) ou corriger la quantité ». Règle unique `billing_rules.rebate_problem`, appliquée à la création, à l'enregistrement du brouillon, à l'aperçu et à l'émission (même si la base a été forcée). |
| Libellé | Obligatoire quand le montant est négatif ; doit tenir sur la ligne des totaux (contrôle 11 existant, qui mesure déjà le montant négatif). |
| TVA | « Soumis à TVA » : la remise réduit la base TVA et la TVA. « Hors TVA » : la TVA reste calculée sur la prestation. Calcul en `Decimal` (jamais de flottants), arrondi au centime demi-supérieur, une seule fois sur la base entière (règle `amounts` inchangée). |
| PDF | **Remplacé le 28.11.2026 par le choix du propriétaire (BILL-RC52-PREPARER, voir `docs/RC52-NOTES.md`)** : la remise s'imprime AVANT la TVA, libellé tel que saisi, puis « TOTAL HT » : SOUS-TOTAL 14 300,00 / 2 days offered -1 300,00 / TOTAL HT 13 000,00 / TAUX TVA 8,10% / TVA 1 053,00 / TOTAL 14 053,00 ; remise hors TVA : même place, libellé suivi de « (hors TVA) », TVA calculée sur le SOUS-TOTAL. (Version du 27.11 : ligne « AUTRES — 2 days offered (soumis à TVA) » sous la TVA.) PDF des factures sans remise : identiques à l'octet (voir § 4). |
| Contrôles d'émission | Nouveau contrôle n° 16 (non dérogeable, affiché seulement pour un brouillon avec remise) : libellé présent, remise dans ses limites, total positif. Sans remise, la liste des contrôles est exactement celle d'avant. |
| Écran du brouillon | Aperçu des totaux recalculé en direct avec la remise, ligne « dont total HT après remise », encadré d'alerte « Brouillon non enregistrable : … » si la remise est trop grande ou le total nul. Champ sans `min="0"` (le signe moins passe au clavier). Écran d'émission : « Remise « AUTRES » −1 300,00 (HT après remise 13 000,00) ». |
| QR-facture | Montant du bulletin = total TTC après remise (14 053,00 dans l'exemple). |
| Suivi des paiements, rappels | Montant dû = total après remise (suivi, PDF de rappel, module Fin d'année « paiements »). |
| Chiffre d'affaires | Prévisionnel/réel (`forecast`) et classeur exporté (`gsheet_export`) : la remise **diminue** le chiffre d'affaires (un « AUTRES » positif en reste exclu, comme avant, décision rc37 D6 = A). |
| Grand livre Fin d'année | Facture avec remise : Débiteurs (1100) = TTC après remise, **Réductions (3800) au débit = la remise**, Honoraires (3400) au crédit = prestation avant remise, TVA due au crédit. Le compte 3800 existait déjà (utilisé pour les notes de crédit) : aucun numéro de compte n'a été inventé. Sans remise : écriture d'avant, inchangée. |
| Notes de crédit | Logique inchangée pour les factures sans remise. Facture avec remise : une note ne crédite jamais un « AUTRES » positif ; une note totale reprend la remise et rend exactement le total après remise ; écran de la note : explication de la remise au lieu du champ « AUTRES crédité ». Le message « utiliser une note de crédit » reste là où il est vrai (corriger une facture **déjà émise**). |
| Plafond SQL des opérations d'une note | Voir § 6 : le déclencheur `credit_ops_within_note` est réécrit au démarrage (seule différence de schéma). |
| Guide | `docs/GUIDE-FACTURES.md` : paragraphe « Remise (geste commercial) », tableau des messages mis à jour. |

## 2. Fichiers modifiés (non commités)

- `app/app.py` — `_other_amount` (un seul signe moins), `_checked_other_label` (libellé obligatoire), `rebate_check` (création et enregistrement), aperçu (`warning`, `net_ht`), émission (message en clair + règle de remise).
- `app/billing_rules.py` — `rebate()`, `rebate_problem()`, `TOTAL_NOT_POSITIVE`.
- `app/invoice_checks.py` — contrôle n° 16.
- `app/credit_lines.py`, `app/credit_service.py`, `app/schema_checks.py` — notes de crédit sur une facture avec remise ; plafond SQL ; signalement d'un ancien déclencheur.
- `app/forecast.py`, `app/gsheet_export.py`, `app/fin_annee/paiements/facturation.py`, `app/fin_annee/grandlivre/service.py` — chiffre d'affaires et grand livre.
- `app/templates/invoice_edit.html`, `index.html`, `issue_confirm.html`, `credit_new.html`, `credit_detail.html` — interface.
- `docs/GUIDE-FACTURES.md`.
- Tests : `tests/test_billing_autres_negatif.py` (nouveau, 48 tests) ; `tests/test_ap_drapeau_eteint_rendu.py` (modifié, voir § 5).
- Outil : `outils/pdf_sans_remise_avant_apres.py` (nouveau : produit et compare les PDF sans remise avant/après).
- Captures : `docs/rapports/BILLING-AUTRES-NEGATIF-captures/` ; journaux : `journaux/fonc/autres-neg-*.txt` (listes des lots ; les `.log` sont ignorés par git).

## 3. Calculs vérifiés à la main (22 j × 650,00 − 1 300,00)

Prestation : 22 × 650,00 = **14 300,00**. Total HT après remise : 14 300,00 − 1 300,00 = **13 000,00**.

| TVA | « AUTRES » | Base TVA | TVA | TTC = 14 300 + TVA − 1 300 |
|---|---|---|---|---|
| 8,1 % | soumis | 13 000,00 | 13 000 × 0,081 = **1 053,00** | **14 053,00** |
| 8,1 % | hors TVA | 14 300,00 | 14 300 × 0,081 = **1 158,30** | **14 158,30** |
| 3,8 % | soumis | 13 000,00 | 494,00 | 13 494,00 |
| 3,8 % | hors TVA | 14 300,00 | 543,40 | 13 543,40 |
| 2,6 % | soumis | 13 000,00 | 338,00 | 13 338,00 |
| 2,6 % | hors TVA | 14 300,00 | 371,80 | 13 371,80 |
| 0 % | les deux | — | 0,00 | 13 000,00 |

Arrondis (au centime, demi-supérieur) :
- remise −1 300,33 soumise à 8,1 % : base 12 999,67 × 0,081 = 1 052,97327 → **1 052,97** ; TTC 12 999,67 + 1 052,97 = **14 052,64** ;
- remise −1 299,95 soumise à 10 % : base 13 000,05 × 0,10 = 1 300,005 → **1 300,01** (demi au-dessus) ; TTC **14 300,06** ;
- 1 j × 650 − 0,05 soumis à 8,1 % : 649,95 × 0,081 = 52,64595 → **52,65** ; TTC **702,60**.

**5 centimes** : l'application n'arrondit aucun total à 5 centimes (ni avant ni après ce changement) ; les totaux, le PDF, la QR-facture et le suivi restent au centime (test `test_pas_d_arrondi_a_cinq_centimes_le_total_reste_au_centime` : 14 052,64 CHF imprimé).

Grand livre (8,1 % soumis) : débit Débiteurs 14 053,00 + Réductions 1 300,00 = 15 353,00 ; crédit Honoraires 14 300,00 + TVA due 1 053,00 = 15 353,00 → **équilibré**. Chiffre d'affaires réel = 3400 − 3800 = 13 000,00.

Tous ces chiffres sont aussi vérifiés par les tests (classes `Tva`, `Exports`).

## 4. Tests (chiffres exacts, 28.11.2026)

Environnement : `/root/venvs/rc25-test-venv`, `outils/run_tests_isolated.py` (base synthétique jetable, dossier temporaire privé) et `outils/run_tests_parallel.py -j 2`.

| Lancement | Résultat |
|---|---|
| Nouveaux tests `tests.test_billing_autres_negatif` sur le code modifié | **48 tests, OK** (86,8 s) |
| Les mêmes 48 tests sur le code d'avant (`fa3370f` exporté par `git archive` dans `journaux/fonc/autres-neg-base-fa3370f/`, ignoré par git, aucun checkout ; export vérifié fichier par fichier identique à `fa3370f` pour `app/`, `tests/`, `outils/`) | **42 échouent** (18 échecs, 24 erreurs) ; **6 passent**, et doivent passer : ce sont les tests de non-régression (`ancien brouillon « autres » positif identique`, `factures émises avant inchangées`, `montant nul : rien de changé`, `arrondi au centime`, `contrôle 16 absent sans remise`, `le message « note de crédit » reste pour une facture émise`) |
| Suite complète, lot 1 (62 modules) | **1 618 tests, OK** (5 échecs attendus, déjà marqués comme tels dans le projet) |
| Suite complète, lot 2 (41 modules) | **573 tests, 3 échecs** (détail ci-dessous) |
| **Total** | **2 191 tests (103 modules) : 2 188 OK, 3 échecs, 0 erreur** |
| PDF sans remise avant/après (`outils/pdf_sans_remise_avant_apres.py`, 15 PDF : sans « AUTRES » TVA 0 et 8,1 %, « AUTRES » positif hors TVA et soumis, « AUTRES » à 0 avec libellé, lignes manuelles + QR, notes de crédit partielle et totale ; brouillons et factures émises) | **15 PDF comparés, 0 différence** (octet pour octet, SHA-256 identiques) |

Les 3 échecs du lot 2 :
1. `tests.test_rc4.ScreenFormat.test_french_numbers_on_screen` — **préexistant, sans rapport** : il échoue aussi sur le code d'avant `fa3370f` (vérifié). Cause : le calendrier affiche « 25.12 » (Noël, dans les 30 jours depuis le 25.11) et le test refuse tout `>nombre.nombre<` à l'écran. Dépend de la date du jour.
2. et 3. `tests.test_rc51_repeter_migration` (`test_conforme_code_zero`, `test_controles_essentiels_presents`) — **causés par ce changement, attendus**. L'outil compare le code du dépôt à rc50 (`be77084`) et exige « aucune différence » ; lancé directement (journal `journaux/fonc/autres-neg-repeter-migration-rc51.log`) : 30 contrôles, 5 échecs :
   - A3, B4, D6, E5 : le schéma diffère de rc50. Vérifié sur deux bases neuves (avant / après) : **108 objets de chaque côté, un seul différent : le déclencheur `credit_ops_within_note`** (voir § 6). Comptes de lignes et empreinte métier : identiques (B5, B6 OK).
   - C2 : les pages de l'accueil diffèrent de rc50 — c'est l'aide ajoutée sous le champ « AUTRES ». PDF identiques à rc50 (C3, D8 OK) ; retour au code rc50 sur les mêmes données : mêmes pages et PDF (E4 OK).
   Ces deux tests ne sont **pas modifiés** (décision n° 2 ci-dessous).

## 5. Test existant modifié

`tests/test_ap_drapeau_eteint_rendu.py` (aucun test supprimé, aucune assertion retirée) : ce test compare à l'octet le rendu des écrans à une référence figée. Les fragments **nouveaux** de cette mission (aide sous le champ, ligne « dont total HT après remise », encadré d'alerte, texte du libellé, script de l'aperçu) sont ramenés à leur texte d'avant **avant** la comparaison ; tout autre écart reste détecté, et un fragment attendu mais absent fait échouer le test. Aucun test n'exigeait le refus du montant négatif.

## 6. Changement de schéma (à connaître pour la release)

Le plafond SQL des remboursements/imputations d'une note de crédit (`credit_ops_within_note`) appliquait la TVA à « AUTRES » quel que soit son traitement. Pour une remise **hors TVA**, ce plafond tombait **sous** le vrai TTC : une note totale sur une telle facture n'aurait pas pu être remboursée en entier. Nouveau plafond = le plus grand de l'ancienne formule et de la formule exacte : **jamais plus bas qu'avant** pour une note existante, exact pour une remise.
- Le déclencheur est réécrit automatiquement au démarrage (aucune ligne de données modifiée) ; `schema_checks` signale un ancien déclencheur restant.
- Retour arrière vers rc50/rc51 : leur code garde le nouveau déclencheur (il contient déjà le marqueur qu'ils vérifient) ; comme il n'est jamais plus strict, rien ne casse (contrôle E4 de la répétition : pages et PDF de rc50 identiques).

## 7. Captures (`docs/rapports/BILLING-AUTRES-NEGATIF-captures/`, un seul Chromium, `--workers=1`)

- `01-brouillon-remise-1280-page.png`, `01-brouillon-remise-1280-totaux.png` — brouillon de l'exemple à 1280 px (version du 28.11) : SOUS-TOTAL 14 300,00 ; Remise « AUTRES » −1 300,00 ; TOTAL HT après remise 13 000,00 ; TVA 1 053,00 ; TOTAL TTC 14 053,00 ; aide sous le champ et phrase « une remise (montant négatif) s'imprime avant la TVA, suivie du TOTAL HT » au-dessus des lignes.
- `02-brouillon-remise-390-page.png`, `02-brouillon-remise-390-totaux.png` — le même au format téléphone (390 px).
- `03-erreur-total-nul-apercu-1280.png`, `03-erreur-total-nul-enregistrement-1280.png`, `04-…-390.png` — total nul : alerte de l'aperçu, puis refus de l'enregistrement (« Brouillon non modifié : le total de la facture serait nul ou négatif (0,00 CHF) : une facture doit être d'un montant positif. … »).
- `05-controles-emission-1280.png` — écran de contrôle avant émission (contrôle n° 16).
- `06-facture-essai.pdf`, `06-facture-essai-page1.png` — facture d'essai émise, **refaite le 28.11.2026** (BILL-RC52) : SOUS-TOTAL 14 300,00 ; 2 days offered -1 300,00 ; TOTAL HT 13 000,00 ; TAUX TVA 8,10% ; TVA 1 053,00 ; TOTAL 14 053,00 CHF. Les captures 01 à 05 ont été refaites le même jour (même outil) : l'écran du brouillon montre la remise et le TOTAL HT avant la TVA.

## 8. Points ouverts

1. **Clavier mobile réel** : le champ est `type="number"` sans minimum. Vérifié dans Chromium à 390 px ; **pas vérifié sur un vrai iPhone/Android** (sur certains claviers numériques iOS, le signe moins peut manquer). Le serveur accepte « -1300 » et « -1300,50 » ; dans un champ `type="number"`, la virgule dépend de la langue du navigateur.
2. **Affichage « -1300.0 »** dans le champ (capture 1280) : la valeur enregistrée est réaffichée avec un « .0 » (même comportement qu'avant pour un montant positif, ex. « 120.0 ») ; cosmétique, non corrigé ici.
3. Le champ « Date de facture » s'affiche « mm/dd/yyyy » dans le Chromium des captures (langue du navigateur de test, préexistant).
4. ~~Les tests `test_rc51_repeter_migration` resteront en échec~~ — traité le 28.11 (BILL-RC52-PREPARER) : ses 2 tests sont des échecs attendus (`expectedFailure`, raison écrite) ; la migration rc51 → rc52 est répétée par `outils/repeter_migration_rc52.py` (25 contrôles, 0 échec).
5. ~~`test_rc4.test_french_numbers_on_screen` échoue jusqu'à fin décembre~~ — corrigé le 28.11 (BILL-RC52-PREPARER) : le test ne dépend plus de la date du jour.
6. Dossiers jetables laissés dans `journaux/fonc/` (ignorés par git, la suppression de fichiers m'est interdite) : `autres-neg-base-fa3370f/`, `autres-neg-schema/`, `autres-neg-pdf/`, `autres-neg-captures-db/`. À supprimer par le superviseur s'il le souhaite.
7. La page « Mes actions » du propriétaire n'a pas été mise à jour (hors du dossier autorisé pour cette mission) : à inscrire par le superviseur avec la décision 1.

## 9. Décisions à faire valider (recommandation en premier)

1. **Comptabilisation de la remise** — Recommandé : garder « Honoraires (3400) = montant avant remise, Réductions (3800) = remise » (même compte que les notes de crédit ; la remise reste visible en comptabilité). Autre option : comptabiliser directement le net sur 3400 (pas de ligne 3800). À confirmer avec la fiduciaire.
2. **Tests de répétition rc51** — Recommandé : pour rc52, créer `outils/repeter_migration_rc52.py` (rc51 → rc52) qui attend **exactement** la réécriture du déclencheur `credit_ops_within_note` et les fragments d'écran de la remise, et figer `test_rc51_repeter_migration` sur le commit de rc51 (code extrait de git, comme rc50) au lieu du code du dépôt. Autre option : adapter l'outil rc51 lui-même (déconseillé : il documente une release déjà relue).
3. **Remise et chiffre d'affaires** — Recommandé (fait) : la remise diminue le chiffre d'affaires, alors qu'un « AUTRES » positif en reste exclu (décision rc37 D6 = A). À confirmer.
4. **Libellé imprimé** — Tranché par le propriétaire le 28.11.2026 : libellé tel que saisi, AVANT la TVA, puis « TOTAL HT » (voir `docs/RC52-NOTES.md`).

## 10. Lots de commit proposés (NON faits ; le superviseur commite)

1. `feat(billing): remise « AUTRES » négative sur la facture (saisie, bornes, contrôle 16, aperçu, émission)` — `app/app.py`, `app/billing_rules.py`, `app/invoice_checks.py`, `app/templates/invoice_edit.html`, `app/templates/index.html`, `app/templates/issue_confirm.html`.
2. `feat(credit): notes de crédit d'une facture avec remise ; plafond SQL des opérations exact (déclencheur réécrit au démarrage)` — `app/credit_lines.py`, `app/credit_service.py`, `app/schema_checks.py`, `app/templates/credit_new.html`, `app/templates/credit_detail.html`.
3. `feat(rapports): la remise diminue le chiffre d'affaires ; grand livre Fin d'année au compte 3800` — `app/forecast.py`, `app/gsheet_export.py`, `app/fin_annee/paiements/facturation.py`, `app/fin_annee/grandlivre/service.py`.
4. `test(billing): remise « AUTRES » négative (48 tests) ; rendu drapeau éteint neutralise les fragments de la remise ; outil PDF avant/après` — `tests/test_billing_autres_negatif.py`, `tests/test_ap_drapeau_eteint_rendu.py`, `outils/pdf_sans_remise_avant_apres.py`.
5. `docs(billing): guide des factures, compte rendu et captures BILLING-AUTRES-NEGATIF` — `docs/GUIDE-FACTURES.md`, `docs/rapports/BILLING-AUTRES-NEGATIF.md`, `docs/rapports/BILLING-AUTRES-NEGATIF-captures/`, `journaux/fonc/autres-neg-lot1.txt`, `autres-neg-lot2.txt`, `autres-neg-modules.txt`, `autres-neg-preuve-base-echecs.txt` (liste des 42 tests en échec sur `fa3370f`) (facultatif).

## 11. Pour une release rc52 (à faire plus tard, rien n'est fait)

1. Décisions 1 à 3 validées par le propriétaire.
2. Commits ci-dessus ; version `9.2-rc52` ; notes de version (remise sur facture ; **réécriture du déclencheur `credit_ops_within_note` au démarrage**, aucune donnée modifiée).
3. Outil et test de répétition rc51 → rc52 (décision 2) sur une base fictive : schéma identique sauf ce déclencheur, comptes et empreinte métier identiques, PDF des factures existantes identiques, retour arrière vers rc51.
4. Suite complète en lots, verte hormis l'échec daté de `test_rc4` (ou corrigé entre-temps).
5. Vérification du champ sur un vrai téléphone (point ouvert 1).
6. Procédure de préparation habituelle (`outils/preparer_release.py`) et déploiement **par le pilote** seulement, après GO du propriétaire.

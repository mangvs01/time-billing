# BILL-RC52-PREPARER — Time Billing 9.2-rc52 préparée (rc51 + remise « AUTRES » négative)

28/11/2026, dépôt `/root/billing-autres-neg`, branche `mission/billing-autres-negatif-20261127` (HEAD `60abab5`). Données fictives seulement ; aucune base de production, aucun conteneur, aucun déploiement, aucun `.env`, aucun script de `procedure/` exécuté, `preparer_release.py` non lancé, **aucun commit**, aucun push. Notes de version : `docs/RC52-NOTES.md`.

## 1. Fait

| Étape | Ce qui est fait | Fichiers |
|---|---|---|
| 0. Choix du propriétaire (28/11 08:50) | PDF : une remise (« AUTRES » négatif) s'imprime **avant la TVA** : SOUS-TOTAL / libellé tel que saisi / TOTAL HT / TAUX TVA / TVA / TOTAL. Remise **hors TVA** : même place, libellé suivi de « (hors TVA) », TVA calculée sur le SOUS-TOTAL (14 300,00 × 8,1 % = 1 158,30 ; TOTAL 14 158,30), testé exactement. Sans remise et « AUTRES » positif : ordre et octets inchangés (fonction `invoice_totals`, branche d'avant recopiée à l'identique). Écran du brouillon : même ordre (Remise « AUTRES », TOTAL HT après remise, puis TVA ; ligne « AUTRES » cachée quand il y a une remise). | `app/pdf_layout.py`, `app/templates/invoice_edit.html`, `docs/GUIDE-FACTURES.md`, `tests/test_billing_autres_negatif.py` (5 tests d'impression), `tests/test_ap_drapeau_eteint_rendu.py` (nouveaux fragments neutralisés), captures + `capturer.js` |
| 1. Version | `VERSION="9.2-rc52"` ; assertions de version de `tests/test_calendrier.py` et `tests/test_rc41_stc_gem.py` (plus aucun « 9.2-rc51 » dans `tests/`, sauf le numéro fictif de `test_preparer_release.py`, non touché comme pour rc51) ; `docs/RC52-NOTES.md`. | `app/app.py`, 2 tests, `docs/RC52-NOTES.md` |
| 2. Répétition rc51 → rc52 | `outils/repeter_migration_rc52.py` + `tests/test_rc52_repeter_migration.py` (code rc51 par `git archive fa3370f`, base fictive). Les 2 tests de `test_rc51_repeter_migration` (comparaison à rc50 par construction) sont en `expectedFailure` avec la raison écrite au-dessus, comme les 5 échecs attendus existants (`test_procedure_adverse` 2, `test_procedure_residuel` 3) ; l'outil rc51 n'est pas modifié. | `outils/repeter_migration_rc52.py`, `tests/test_rc52_repeter_migration.py`, `tests/test_rc51_repeter_migration.py` |
| 3. Test daté | `test_rc4.test_french_numbers_on_screen` : seul le bloc date du calendrier (`<span class="cal-date"><b>JJ.MM</b>…`, jour et mois réels vérifiés) est retiré avant le contrôle ; tout autre `>nombre.nombre<` reste refusé ; test de contrôle ajouté (Noël rendu par la vraie macro, faux jour.mois refusé). | `tests/test_rc4.py` |
| Rapport de la remise | § 7 (capture 01) et § 8 (points 4 et 5, traités) mis à jour. | `docs/rapports/BILLING-AUTRES-NEGATIF.md` |

## 2. Chiffres (tous lancés et lus dans cette session, 28/11/2026)

| Lancement | Résultat |
|---|---|
| `run_tests_parallel.py -j 2` (suite complète) | **Ran 2199 tests in 227.7s — OK (expected failures=7)** (5 attendus du projet + 2 de `test_rc51_repeter_migration`) |
| Séquentiel `run_tests_isolated.py tests.test_import tests.test_fin_annee` | **57 tests, OK** |
| `outils/repeter_migration_rc52.py` | **25 contrôles, 0 échec → CONFORME** (B2 : un seul objet différent, `[('trigger', 'credit_ops_within_note')]` ; B4 : 27 tables, 45 084 lignes identiques ; B6 : `fin-annee.db` identique ; C3 : 15 écrans identiques ; C4 : 8 PDF identiques ; C6 : brouillon avec remise dans l'ordre du propriétaire ; E2-E5 : retour rc51) |
| `outils/pdf_sans_remise_avant_apres.py`, rc51 (`fa3370f`) contre rc52, produits le même jour | **15 PDF, 0 différence** (octet pour octet). Remarque : comparés à la production d'« avant » du 27/11, les 15 différaient — c'est la date du jour imprimée (brouillons, date d'émission), pas le code ; refait le même jour pour une comparaison équitable. |
| `capturer.js` (instance jetable 127.0.0.1:8766, base fictive neuve `journaux/fonc/rc52-captures-db-2/`) | **TOUT PASSE** (19 contrôles), instance arrêtée (plus aucune écoute sur 8766, vérifié) |

Rapprochement : 2191 (`60abab5`) + 4 (impression de la remise : 5 tests remplacent l'ancien) + 1 (`test_rc4`) + 3 (`test_rc52_repeter_migration`) = **2199**.

**Captures lues** (`docs/rapports/BILLING-AUTRES-NEGATIF-captures/`, refaites dans cette session) : `06-facture-essai-page1.png` — SOUS-TOTAL 14 300,00 CHF / 2 days offered -1 300,00 CHF / TOTAL HT 13 000,00 CHF / TAUX TVA 8,10% / TVA 1 053,00 CHF / TOTAL 14 053,00 CHF, aucune ligne « AUTRES » ; le montant du SOUS-TOTAL est en Cambria gris, comme sur le modèle de référence (inchangé). `01-…-1280-totaux.png` et `02-…-390-totaux.png` — même ordre à l'écran (SOUS-TOTAL, Remise « AUTRES » −1 300,00, TOTAL HT après remise 13 000,00, TVA 1 053,00, TOTAL TTC 14 053,00), phrase d'aide « une remise (montant négatif) s'imprime avant la TVA, suivie du TOTAL HT » présente (absente des captures de la session précédente, d'où la reprise).

## 3. Ce qui n'a PAS été vérifié

- Aucun commit (interdit par ma consigne) ; `preparer_release.py` non lancé ; donc la suite dans la **copie figée** sans git n'a pas tourné (attendu : `OK (skipped=6, expected failures=5)`, les 2 tests de répétition étant ignorés sans dépôt).
- Rien sur le serveur : `prod-rc52.conf`, `.env.rc52`, chaîne 10 → 50, `90-rollback.sh`, droits du volume.
- L'écran **d'édition d'un brouillon** n'est pas dans les 15 écrans comparés par la répétition (il change volontairement : lignes de remise cachées, phrase d'aide, script de l'aperçu) ; ces changements sont couverts par `test_ap_drapeau_eteint_rendu` (fragments exacts neutralisés, tout autre écart détecté) et `test_billing_autres_negatif`.
- PDF d'une facture **émise avec remise hors TVA** vérifié par test (texte du PDF), pas en image.
- Pas de vrai téléphone (signe moins au clavier numérique iOS), Chromium seulement, thème sombre seulement.
- `outils/repetition_fin_annee.py` (gunicorn, ports au hasard) non relancé.

## 4. Points ouverts

1. Copie figée de rc51 en production : **`9.2-rc51-e53f4eb`** ; la répétition et le test prennent `fa3370f` (= `e53f4eb` + 3 fichiers de documentation, vérifié par `git diff --stat` : aucun fichier de code). Aucun impact, à savoir pour le retour arrière (cible `9.2-rc51-e53f4eb`).
2. Retour arrière **après** l'émission d'une facture avec remise : rc51 l'affiche (PDF figé) mais ne sait pas traiter une remise (notes de crédit, chiffre d'affaires, grand livre). Écrit dans RC52-NOTES ; à décider au cas par cas.
3. Contrôle « brouillon fictif avec remise » après mise en ligne : il crée puis supprime un brouillon en production (numéro libéré, suppression tracée au journal d'audit). Alternative : le faire sur un brouillon existant en remettant « AUTRES » à 0 après.
4. Décisions encore ouvertes de la remise (BILLING-AUTRES-NEGATIF § 9) : compte 3800 ; remise qui diminue le chiffre d'affaires.
5. Fichiers non suivis laissés par la mission précédente : `journaux/fonc/autres-neg-lot1.txt`, `autres-neg-lot2.txt`, `autres-neg-modules.txt`, `autres-neg-preuve-base-echecs.txt` (proposés en facultatif au lot 5 de BILLING-AUTRES-NEGATIF, non commités dans `60abab5`). Dossiers jetables ajoutés (ignorés par git, suppression interdite pour moi) : `journaux/fonc/rc52-captures-db-2/`, `journaux/fonc/autres-neg-pdf/avant-rc51-2811/`, `journaux/fonc/autres-neg-pdf/apres-rc52/`.
6. Page « Mes actions » du propriétaire non mise à jour (hors du dossier autorisé) : la tâche n° 516 (« remise : en construction ») et le GO de mise en ligne rc52 sont à traiter par le superviseur.

## 5. Commits proposés (NON faits ; un par étape, à faire par le superviseur)

1. `feat(billing): remise « AUTRES » imprimée avant la TVA, puis TOTAL HT (choix du propriétaire 28/11) ; hors TVA = « (hors TVA) », TVA sur le SOUS-TOTAL ; même ordre à l'écran du brouillon ; PDF sans remise identiques à l'octet` — `app/pdf_layout.py`, `app/templates/invoice_edit.html`, `docs/GUIDE-FACTURES.md`, `tests/test_billing_autres_negatif.py`, `tests/test_ap_drapeau_eteint_rendu.py`, `docs/rapports/BILLING-AUTRES-NEGATIF.md`, `docs/rapports/BILLING-AUTRES-NEGATIF-captures/` (12 fichiers : 11 captures et PDF, plus `outils/capturer.js`).
2. `chore(release): version 9.2-rc52 ; notes de version RC52` — `app/app.py`, `tests/test_calendrier.py`, `tests/test_rc41_stc_gem.py`, `docs/RC52-NOTES.md`.
3. `test(billing): répétition de migration rc51 -> rc52 (25 contrôles, 0 échec) ; tests rc51 en échec attendu (comparent à rc50 par construction)` — `outils/repeter_migration_rc52.py`, `tests/test_rc52_repeter_migration.py`, `tests/test_rc51_repeter_migration.py`.
4. `test(rc4): nombres à la française indépendants du calendrier (Noël « 25.12 » excusé, rien d'autre)` — `tests/test_rc4.py`.
5. `docs(billing): rapport BILL-RC52-PREPARER` — `docs/rapports/BILL-RC52-PREPARER.md`.

## 6. Commande de préparation de la release (pour le superviseur, après les commits)

```
cd /root/billing-autres-neg
/root/venvs/rc25-test-venv/bin/python -I outils/preparer_release.py <sha du dernier commit> rc52 \
    --sortie /root/time-billing-releases --conf-precedente <chemin de prod-rc51.conf> \
    --branche mission/billing-autres-negatif-20261127 \
    --note "rc51 + remise « AUTRES » négative imprimée avant la TVA ; déclencheur credit_ops_within_note réécrit au démarrage, aucune donnée modifiée"
```
Attendu : VERSION `9.2-rc52` reconnue, suite verte dans la copie jetable `OK (skipped=6, expected failures=5)`, copie figée `9.2-rc52-<sha7>`, `prod-rc52.conf` (seuls `SOURCE_APP`, `SOURCE_REQ`, `RC_IMAGE` changent) et `RESUME-rc52.txt`. Puis la séquence de `docs/RC52-NOTES.md` (sauvegarde, `.env.rc52` = `.env` de rc51 avec `FIN_ANNEE_ENABLED=1`, chaîne 10 → 50, contrôles).

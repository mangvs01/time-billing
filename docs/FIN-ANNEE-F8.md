# Fin d'année — lot F8 « Finition et mise en production »

Éteint par défaut comme F0-F7 (`FIN_ANNEE_ENABLED`). Données de test **fictives**, aucune base de production, aucun réseau, rien exécuté en production. Société à Genève, **non assujettie à la TVA**.

## 1. Ce que fait le lot
1. **Revue indépendante par deux sous-agents** (opus et sonnet, même brief, lecture seule, sans voir l'avis de l'autre) : `docs/fin-annee-revues/REVUE-OPUS.md`, `REVUE-SONNET.md`, et `SYNTHESE.md` (ce qui est retenu, ce qui est écarté et pourquoi). 22 + 20 constats ; 9 communs aux deux. Aucune consultation ChatGPT n'a été faite (non demandée).
2. **Corrections retenues** (toutes testées dans `tests/test_fin_annee_revue.py`, 40 tests) : double comptage des paiements pas rapprochés et des anciennes factures (`paiements/suivi.py`), paiement partiellement rapproché, encaissement classé en produit (refusé), annulation d'un rapprochement, bénéfice avant impôt identique partout, capital propre sans le compte 2850, acomptes de trésorerie, solde estimé à 0, récurrences sur tout l'historique, travaux en cours sans perte fictive, travaux en cours limités à l'exercice courant, ligne « Compte UBS au 31.12 » dans Et si ?, 404 uniforme drapeau éteint (toutes méthodes), export sans caractère de contrôle, chiffres non ASCII, chemins SQLite échappés, sens de [S] clarifié, alertes de trésorerie.
3. **Nouvelle page « Vue d'ensemble »** (`/fin-annee/vue-ensemble`, prévue au plan § 1.1 mais jamais construite) : mêmes chiffres que Grand livre, Impôt et Trésorerie (`ensemble.py`, fonction pure) ; **surveillance du seuil de TVA** de 100 000 CHF (alerte dès 80 %, valeur dans le fichier de données fiscales, statut « à vérifier »).
4. **Sauvegarde JSON propre à Fin d'année** + restauration dans une base neuve (`sauvegarde.py`, `/fin-annee/sauvegarde.json`) : le JSON existant ne contient pas `fin-annee.db`.
5. **Recette de bout en bout** sur un jeu fictif d'une année entière : `docs/RECETTE-FIN-ANNEE.md`, `tests/recette_fin_annee.py`, `outils/recette_fin_annee.py`, captures `docs/captures-fin-annee-f8/` (390 et 1280 px).
6. **Documents** : `docs/GUIDE-FIN-ANNEE.md` (propriétaire, français simple) ; `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` (drapeau, base, sauvegardes, retour arrière, **rien exécuté**).

## 2. Effet sur les chiffres des lots précédents (volontaire)
Les valeurs de référence des tests F4, F6 et F7 qui contenaient le double comptage de la facture 2026-31 (déjà payée au relevé, jamais rapprochée) ont été **corrigées de −1 500,00** : compte UBS prévu 63 607,34 → **62 107,34** (normal) et 59 322,34 → **57 822,34** (prudent) ; point bas de la marge négative −1 726,00 → −3 226,00 ; 1100 prévu −17 033,33 → −15 533,33. Le calcul d'impôt (F5) est inchangé (le bénéfice avant impôt ne bouge pas : 25 199,34).

## 3. Tests
- Nouveaux : `tests/test_fin_annee_revue.py` (40) et `tests/test_fin_annee_recette.py` (11, jeu d'une année entière). Test statique « aucun réseau » étendu aux nouveaux fichiers (verts).
- **Suite complète en 6 lots** (`outils/run_tests_isolated.py`), chacun sous 10 minutes : A (fin_annee, comptes, import, rapprochement, revue, recette, empreinte métier) **268** en 6 min 32 ; B (grand livre, impôt, trésorerie, simulateur) **273** en 6 min 30 ; C **336** en 2 min 25 ; D **261** en 2 min 36 ; E **256** en 2 min 09 ; F **278** en 1 min 43 → **1 672 tests, tous OK** (9 échecs attendus déjà déclarés dans le dépôt : 5 + 4). Avant les corrections de la revue : 1 621 + ce lot.
- `tests.test_empreinte_metier` vert : factures, PDF et tables métier identiques drapeau éteint / allumé ; `golden_layout.json` inchangé.
- Les tests ne prouvent ni l'exactitude fiscale ni la lecture d'un vrai relevé UBS.

## 4. Fichiers
Modifiés : `app/fin_annee/` (`comptabilite/service.py`, `grandlivre/{export,service}.py`, `impot/service.py`, `impot/donnees/donnees-fiscales.json`, `journal.py`, `paiements/{facturation,service}.py`, `simulateur/{fiches,service}.py`, `tresorerie/{calendrier,service}.py`, `web.py`) ; gabarits `_fin_annee_nav.html`, `fin_annee.html`, `fin_annee_grand_livre.html`, `fin_annee_impot.html`, `fin_annee_tresorerie.html` ; tests F-annee existants (valeurs de référence). Créés : `app/fin_annee/{ensemble,sauvegarde}.py`, `app/fin_annee/paiements/suivi.py`, `app/templates/fin_annee_ensemble.html`, `tests/{recette_fin_annee,test_fin_annee_recette,test_fin_annee_revue}.py`, `outils/recette_fin_annee.{py,js}`, docs et captures. **Aucun script de sauvegarde, de déploiement, de compose ni de proxy n'a été touché.**

## 5. Limites et points ouverts
1. Les **paiements groupés ou partiels non rapprochés** ne sont pas devinés : ils sont signalés (le double emploi reste possible tant qu'ils ne sont pas rapprochés). Depuis F9 : encadré en tête de la Vue d'ensemble (nombre, montant, lien vers « Paiements et factures »).
2. « Et si ? » : **corrigé en F9** — la trésorerie « après » tient compte de la baisse d'impôt simulée sur une échéance « solde » estimée (sans montant saisi) qui tombe dans l'horizon ; une échéance à montant saisi ne bouge pas.
3. Exercices autres que l'année en cours : carnet et encaissements prévus partent de la date du jour ; seules les heures non facturées sont neutralisées (alerte).
4. Simulateur : **corrigé en F9** — le formulaire est en POST, plus aucune saisie dans l'adresse (une adresse portant des saisies est ignorée). Le « jeton CSRF » n'existe pas dans l'application : la protection commune est le cookie SameSite et le refus des requêtes d'un autre site (`security.cross_site`), qui couvrent ce POST.
5. Flux `.ics` connecté : montants d'échéances fiscales présents (décision du propriétaire).
6. Sauvegarde quotidienne et distante de `fin-annee.db` : **non modifiées** (scripts sous garde d'approbation) ; proposition dans `FIN-ANNEE-MISE-EN-PRODUCTION.md`.
7. Données fiscales (taux fédéral, plafonds 3a, amortissements, seuil TVA) écrites de mémoire, « à vérifier » ; jamais confrontées à Fedlex (pas de réseau) ni à un vrai avis de taxation.
8. Jamais vu un vrai relevé UBS : le premier import réel est un test.
9. Fichier `tests/_dbg_tmp.py` : diagnostic temporaire vidé (l'agent n'a pas le droit de supprimer des fichiers) — **à supprimer**.

## 6. Décisions à faire valider
Sauvegarde distante incluant `fin-annee.db` ou non (recommandation : oui, chiffrée côté client) ; approbation de la modification de `backup-quotidien.sh` (proposée, non appliquée) ; montants dans le .ics connecté ; garder le simulateur en GET ou passer en POST ; coût horaire des travaux en cours (méthode de la fiduciaire) ; relecture fiduciaire des données fiscales ; feu vert d'activation.

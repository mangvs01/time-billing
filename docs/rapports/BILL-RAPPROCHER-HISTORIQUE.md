# BILL-RAPPROCHER-HISTORIQUE — rapprocher les paiements avec les factures historiques, expliquer « semble déjà payée », calmer deux alertes

Retour du propriétaire du 02/12/2026 sur les 4 « À regarder » de la vue Grand livre. Branche `wip/bill-rc54-classement-20261130`, à partir de rc56 (5398568).
**Aucun commit, aucun push, aucun déploiement, aucun accès à la base de production.** Toutes les données des tests, de la recette et des captures sont inventées.

## Ce qui a été fait

### 1. Les factures historiques peuvent être rapprochées (écran « Paiements et factures »)
- Pour chaque paiement pas encore rapproché, l'écran propose **toutes** les factures historiques **validées** qui ont **le même montant au centime**
  (TTC = HT : une facture historique ne porte pas de TVA) et qui sont **datées au plus tard le jour du paiement**. La plus proche en date vient en premier.
  On voit le **mandat** et la **date** de la facture historique (pas de numéro : on n'en invente pas ; la référence de l'ancien tableau est montrée si elle existe).
- **Rien n'est relié d'office** : un bouton « Confirmer : ce paiement règle cette facture historique » par proposition. Le rapprochement apparaît ensuite dans
  « Rapprochements enregistrés » avec un bouton **Annuler** (la trace reste ; la paire n'est plus reproposée, mais elle peut être reconfirmée à la main).
- Le contrôle est refait au moment du clic : montant identique à ce qui reste du paiement, facture pas postérieure, facture pas déjà reliée, paiement pas déjà relié.
- **Pas de produit en double** : la facture historique est déjà au grand livre (débiteurs / honoraires) ; le paiement relié va en débiteurs (1100) et quitte le
  compte d'attente, exactement comme un paiement relié à une facture numérotée. Le bouton « Classer » le range aussi en 1100 ; « Annuler » retire ce classement.
- **Jamais une créance** : les factures historiques n'entrent ni dans les débiteurs ouverts ni dans l'argent à recevoir ; une ligne dit combien sont validées et combien reliées.
- Un paiement relié à une facture historique ne peut plus être rapproché d'une facture numérotée (« annuler d'abord »).
- Stockage : migration **additive v10** (créations seulement) : `fin_rapprochement_historique` (lien paiement ↔ facture historique, annulable, figé comme
  les autres rapprochements), `fin_suivi_exclusion` (« ce n'est pas elle »), `fin_avis` (constats du propriétaire par exercice). Retour arrière : `schema.retour_v9()`
  (ou `rollback` complet). La base de facturation reste en lecture seule (vérifié octet par octet).

### 2. Ordre de priorité (suivi.partager, utilisé par le grand livre et la trésorerie)
- Un paiement libre qui peut régler une facture **historique** (même montant, payé le jour de la facture ou après) lui est **d'abord** attribué ; une facture
  **numérotée** n'est « déjà payée » que si un paiement de même montant reste libre ensuite.
- Sur l'écran Paiements, quand un paiement a aussi une proposition « même montant, même nom » pour une facture numérotée, la facture historique est montrée
  avant, avec la phrase « La proposition ci-dessous (facture numérotée de même montant) passe après ». Une référence de paiement ou un numéro de facture cité dans
  le message restent plus forts (rapprochement sûr inchangé).
- Test inventé du cas « deux factures de même montant et même date » (une historique, une numérotée, un seul paiement après elles) : avant, la numérotée était
  « déjà payée » ; maintenant elle est **à encaisser** (écriture prévue au lendemain du dernier relevé) et le paiement est rapporté à la facture historique.
- Conséquence attendue sur votre dossier (non vérifié ici, accès à la production interdit) : la facture numérotée signalée « semble déjà payée » ne devrait plus l'être
  et redevenir « à encaisser », et les paiements non rapprochés devraient apparaître avec leur facture historique proposée.

### 3. Alerte « semble déjà payée » explicite (une ligne par facture)
Exemple inventé, tel qu'affiché :
> La facture 2026-02 (mandat « Mandat Beta ») du 04.05.2026 (1’800.00 CHF) semble déjà payée : un paiement de 1’800.00 CHF reçu le 20.05.2026 de « Beta Imaginaire Sàrl »
> est dans le relevé, du même montant et arrivé après la date de la facture, sans être relié à aucune facture. L'application le suppose : elle ne compte donc pas cette
> facture comme encaissement à venir.

Deux boutons : **« Rapprocher : ce paiement règle cette facture »** (rapprochement à la main, retour au grand livre) et **« Ce n'est pas elle : la compter à encaisser »**
(mémorisé ; la ligne devient « OK — La facture … est comptée à encaisser : vous avez indiqué que le paiement … ne la règle pas » avec **Annuler**). Même règle dans la trésorerie.

### 4. Premier relevé
Bouton **« C'est normal : pas de mouvements avant cette date »**, mémorisé pour l'exercice **et pour cette date** (si un relevé plus ancien ou plus récent change la date
de début, l'alerte revient). La ligne devient « OK — Premier relevé le 09.01.2026 : vous avez indiqué qu'il n'y a pas eu de mouvements avant cette date, rien ne manque. »
avec **Annuler**. Le contrôle « Compte UBS du grand livre = solde du dernier relevé » n'est pas touché (test : identique avant / après).

### 5. Seuil de TVA
- Sans constat : comme avant (alerte dès 80 %, alerte au seuil), plus un bouton **« C'est volontaire : ne pas dépasser le seuil »** sur l'alerte à 80 %.
- Avec constat (mémorisé par exercice, **Annuler « c'est volontaire »**) : ligne **Info** « Chiffre d'affaires projeté X CHF sur seuil Y CHF : marge Z CHF » ;
  **ré-alerte en tête de liste** si la marge passe **sous 5 % du seuil**, et toujours au seuil ou au-delà.
- Le seuil reste lu **uniquement** dans le fichier de données fiscales (un test vérifie qu'il n'est écrit ni dans le code du grand livre, ni dans les routes, ni dans la page).
- Une ligne « Info » n'est pas une alerte : elle n'apparaît pas dans les alertes de la vue d'ensemble ni du PDF ; l'export Excel l'écrit « Info — … ».

### Ailleurs
- Vue d'ensemble : « Dont N qui correspondent chacun à une facture historique de même montant : à confirmer d'un clic » ; le lien de l'alerte « semble déjà payée » mène
  au grand livre (là où sont ses boutons).
- Trésorerie : mêmes règles que le grand livre (factures historiques d'abord, « ce n'est pas elle ») ; ses alertes ne sont plus coupées à 3.
- Journal : 6 nouveaux codes (compteurs seulement, aucun montant ni nom).

## Fichiers
Modifiés : `app/fin_annee/schema.py` (v10, `retour_v9`), `app/fin_annee/journal.py`, `app/fin_annee/paiements/{facturation,regles,suivi,service}.py`,
`app/fin_annee/grandlivre/{service,export}.py`, `app/fin_annee/tresorerie/service.py`, `app/fin_annee/ensemble.py`, `app/fin_annee/comptabilite/{service,classement,apprentissage}.py`,
`app/fin_annee/web.py` (6 routes POST), `app/templates/fin_annee_{paiements,grand_livre,ensemble}.html` ;
tests existants ajustés à la v10 : `tests/test_fin_annee{,_comptes,_impot,_rc54_classement,_repetition,_simulateur}.py` (version 9 → 10, 3 tables de plus, retour arrière v10).
Nouveaux : `tests/test_fin_annee_rapprocher_historique.py` (22 tests), `tests/browser/recette-rapprocher-historique.{py,js}`, captures `docs/rapports/BILL-RAPPROCHER-HISTORIQUE-captures/`,
journaux `journaux/fonc/rapprocher-historique-*.txt`, ce rapport.

## Tests (chiffres exacts)
- Nouveaux tests : **22/22 OK**.
- Suite Fin d'année (29 modules, par lots `outils/run_tests_parallel.py -j 3`) : **909 tests OK** (`journaux/fonc/rapprocher-historique-fin-annee-2.txt`).
  Premier passage : 2 échecs (tests qui écrivaient la version 9 ou la liste des retours arrière en dur), corrigés, puis 57/57 sur ces deux modules, puis 909/909.
- Reste du dépôt (84 modules, deux moitiés) : **931 OK (5 échecs attendus)** + **577 OK (4 échecs attendus)** — les mêmes 9 échecs attendus qu'en rc56.
  Total : **2 417 tests** (2 395 en rc56 + 22).
- Recette navigateur (instance jetable, un seul Chromium, sous `flock /tmp/chromium.lock`, 1280 puis 390 px) : **23/23 PASS**, aucune erreur JavaScript, pas de débordement
  horizontal (`journaux/fonc/rapprocher-historique-navigateur.txt`). Captures relues à l'écran : 5 au bureau, 3 au téléphone. Sur les captures d'éléments en 390 px,
  la barre de navigation fixe du bas se superpose à la capture (artefact de capture, la page elle-même défile normalement).

## Décisions restantes (à faire valider)
1. **Constats par exercice ou permanents ?** « C'est volontaire, ne pas dépasser le seuil de TVA » est mémorisé **pour l'exercice** (à recliquer en 2027). Recommandation : garder par exercice.
2. **Priorité aux historiques même si le message cite un numéro de facture** : la règle de priorité (grand livre et trésorerie) ne lit pas le message du paiement. Si un paiement cite
   le numéro d’une facture mais qu'une facture historique a le même montant, il est rapporté à la facture historique dans la prévision (l'écran Paiements, lui, propose toujours le
   rapprochement sûr par le numéro). Recommandation : accepter tel quel (cas rare) ; à affiner si cela se produit.
3. **Factures historiques des années précédentes** : elles sont aussi proposées (exemple : facture de décembre réglée en janvier), la plus proche en date d'abord. Recommandation : garder.
4. **Vérification sur votre vrai dossier** : après déploiement (hors de cette mission), ouvrir « Paiements et factures », confirmer les propositions de factures historiques, puis
   vérifier dans le grand livre que la facture qui « semblait déjà payée » est « à encaisser » et que l'alerte n'apparaît plus. Rien n'a été vérifié sur la copie de production ici.

## Lots de commit proposés (AUCUN commit fait)
1. `feat(fin-annee): schéma v10 additif (rapprochements historiques, « ce n'est pas elle », constats) + lecture des factures historiques + règles pures (candidats, priorité dans suivi.partager)` —
   `schema.py`, `journal.py`, `paiements/{facturation,regles,suivi}.py`, tests existants ajustés à la v10.
2. `feat(fin-annee): Paiements et factures — factures historiques proposées, confirmer / annuler, classées en débiteurs` — `paiements/service.py`, `comptabilite/*`, `web.py` (routes Paiements), `fin_annee_paiements.html`.
3. `feat(fin-annee): grand livre — « semble déjà payée » explicite avec « Rapprocher » / « Ce n'est pas elle », premier relevé « c'est normal », seuil TVA volontaire (info, ré-alerte sous 5 %)` —
   `grandlivre/{service,export}.py`, `tresorerie/service.py`, `ensemble.py`, `web.py` (routes grand livre), `fin_annee_{grand_livre,ensemble}.html`.
4. `test(fin-annee): BILL-RAPPROCHER-HISTORIQUE — 22 tests inventés, recette navigateur 23/23, captures 1280/390, rapport` — nouveaux tests, recette, captures, journaux, ce rapport.

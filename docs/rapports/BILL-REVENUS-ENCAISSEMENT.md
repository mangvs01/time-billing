# BILL-REVENUS-ENCAISSEMENT — Revenus à la date d'encaissement et « Factures à arbitrer » pour la projection du bénéfice (02/12/2026)

Retour du propriétaire sur rc58 (carte 4, 02/12 16:11), mot pour mot : « un revenu compte à la date d'encaissement seulement stp. mais dans ce cas présent pour faire une projection du bilan, tu dois me permettre d'arbitrer si les factures ont été payée ou pas, si elles doivent etre comptabilisée ou pas ».

Point de départ : branche `wip/bill-rc54-classement-20261130`, HEAD f0fd1d9 (9.2-rc58 préparée, pas en ligne). **Aucun commit, aucun push, aucun déploiement ; version de l'application inchangée (9.2-rc58).** Toutes les données des tests et des captures sont inventées. La migration v12 n'a été essayée que sur des bases jetables (pas sur une copie de la production : interdit dans ce lot).

## Ce qui change pour le propriétaire

### 1. Catégories : un revenu compte le jour où l'argent arrive
- Les revenus de l'écran **Fin d'année → Catégories** sont désormais comptés à la **date de banque du paiement reçu**, plus jamais à la date de la facture.
- Une facture **pas encore payée n'apparaît dans aucune période**. Une facture **payée en plusieurs fois** compte à chaque versement, à sa date (« versement 1 sur 2 », « versement 2 sur 2 »). Une facture d'une année précédente payée cette année compte cette année.
- **Clic sur « Honoraires »** : chaque ligne est un paiement reçu, avec sa date de banque, la facture qu'il règle (numéro et date) et la pièce (« Relevé UBS du 20.04.2026, réf. banque … ; facture F-2026-03 du 26.03.2026 »).
- Un avoir n'est plus une ligne à part : le client paie déjà le montant après avoir. Un rabais écrit sur la facture (« Autres » négatif) est réparti sur chaque paiement, en moins (compte 3800).
- Un paiement de client rangé en « Débiteurs » sans facture reliée compte aussi (« Paiement de client pas encore relié à une facture ») ; un remboursement à un client compte en moins.
- Les dépenses ne changent pas (date de paiement). L'en-tête de l'écran dit la règle et renvoie vers « Factures à arbitrer ».

### 2. Nouvel écran « Factures à arbitrer » (Fin d'année, onglet après « Catégories »)
- Liste les factures de l'année **pas payées, ou payées en partie**, d'après les relevés importés (date du dernier relevé rappelée). Pour une facture payée en partie : ce qui a été reçu, à quelle date, et ce qui reste.
- Pour chaque facture, deux choix enregistrés d'un clic :
  - **« Payée » / « Pas encore payée »** (par exemple payée mais le relevé n'est pas encore importé) ;
  - **« À compter » / « À ne pas compter »** dans la projection (facture douteuse, litige…).
- **Par défaut : pas encore payée, et comptée seulement si elle est marquée payée.** Le choix « À compter / À ne pas compter », s'il est posé, passe avant. Une facture payée en partie ne compte que pour ce qui reste (le reçu est déjà dans les paiements).
- Sous chaque facture, une phrase dit si elle est comptée et pourquoi (« Comptée dans la projection : vous l'avez marquée payée. Elle ajoute 4 800,00 CHF au bénéfice projeté. »). Bordure verte si comptée, grise sinon ; le bouton choisi porte une coche écrite (jamais la couleur seule).
- **« Remettre comme avant »** sur chaque facture qui a un choix : elle revient au réglage par défaut.
- En haut, en phrases simples :
  - « Bénéfice projeté pour 2026, avant impôt — Avec les seuls paiements reçus : … » puis « Avec vos choix ci-dessous : … » et « Effet de vos choix : +9 000,00 CHF (2 factures comptées en plus) » ;
  - l'impôt estimé sur ce bénéfice, sans et avec vos choix (si les taux sont saisis dans la page Impôt ; sinon « à calculer ») ;
  - trois totaux : **comptées dans la projection** (montant, nombre), **pas comptées**, **marquées payées par vous** ;
  - repli « D'où viennent ces chiffres ? » : bénéfice du grand livre (factures à leur date), moins les factures de l'année, plus les paiements reçus dans l'année (y compris de factures plus anciennes), moins les mandats encore à facturer dont le paiement arriverait après le 31.12 (délai de paiement réglé), plus les factures que vous comptez.
- **Les choix ne modifient jamais la facture ni le grand livre** : seulement cette projection (vérifié par les tests : base de facturation, grand livre et toutes les autres tables identiques avant / après).
- Choix d'année (2024, 2025, 2026). Aide repliée « À quoi sert cet écran ? » comme partout.

### 3. Base : migration v12 additive
- Nouvelle table `fin_facture_arbitrage` (seulement des créations, aucun `ALTER`, aucune ligne existante touchée). Un changement n'efface rien : l'ancien choix passe à « remplacé » (avec sa date) et un nouveau est ajouté ; « Remettre comme avant » le passe à « remis ». Effacer ou modifier une ligne est refusé par la base (déclencheurs).
- Le choix est lié au numéro de la facture : si une facture changeait de numéro (base restaurée…), l'ancien choix ne s'appliquerait plus.
- `schema.retour_v11()` : retour exact à la v11 (testé : base identique, table par table et ligne par ligne, à celle d'avant la migration ; idempotent). Les retours plus anciens (v10, v9, v8) et le retour complet retirent aussi la v12.

## Où les factures non encaissées entrent dans les calculs (relevé dans le code, rien modifié)
- **Grand livre** (`grandlivre/service.construire`) : chaque facture émise est comptée en produit **à sa date** (débiteurs 1100 / honoraires 3400), avoirs et factures historiques aussi ; l'encaissement d'une facture ouverte est ensuite « prévu » (banque / débiteurs, sans effet sur le bénéfice) ; les mandats à facturer (carnet de commandes) sont des produits « prévus » à la fin de chaque mois.
- **Page Impôt** : impôt calculé sur le bénéfice du grand livre ci-dessus.
- **Et si ?** (simulateur) : le montant proposé est le bénéfice prévu par le grand livre.
- **Vue d'ensemble** : chiffres du grand livre.
- **Trésorerie** : les factures ouvertes y sont des **entrées d'argent attendues** (date de facture + délai), pas du bénéfice.
Ces écrans ne sont pas modifiés dans ce lot : ils comptent toujours les factures à leur date (voir « Décisions »).

## Grand livre légal et export pour la fiduciaire (point 4 de la demande)
**D'après le code, le grand livre et son export Excel pour la fiduciaire (`grandlivre/export.py`, construit à partir de `grandlivre/service.construire`) comptent les revenus à la date de la FACTURE** (créance « Débiteurs » le jour de la facture, puis encaissement qui solde la créance). Rien n'a été changé ici. À faire poser au propriétaire séparément par le pilote (voir « Décisions »).

## Fichiers
Nouveaux :
- `app/fin_annee/encaissements/__init__.py`, `calcul.py` (fonctions pures, bibliothèque standard seulement : parts de revenu par cumul, règle « comptée »), `service.py` (lecture des paiements reçus, choix, écran) ;
- `app/templates/fin_annee_arbitrage.html` (écran) ;
- `tests/test_fin_annee_revenus_encaissement.py` (30 tests) ;
- `tests/browser/recette-revenus-encaissement.{py,js}` (recette navigateur) ;
- `docs/rapports/BILL-REVENUS-ENCAISSEMENT-captures/` (9 captures), ce rapport, journaux `journaux/fonc/revenus-encaissement-*.txt`.

Modifiés :
- `app/fin_annee/schema.py` : v12 (`fin_facture_arbitrage`), `ROLLBACK_V12`, `retour_v11()`, la v12 retirée aussi par les retours plus anciens ;
- `app/fin_annee/categories/service.py` : revenus = encaissements (les écritures « facture », « avoir », « facture historique » du grand livre ne sont plus reprises par Catégories) ;
- `app/fin_annee/web.py` : routes `GET /fin-annee/factures-a-arbitrer`, `POST …/choisir`, `POST …/remettre` (même garde d'accès et même drapeau que le reste de Fin d'année) ;
- `app/fin_annee/journal.py` : codes `arbitrage_ouvert`, `arbitrage_choisi`, `arbitrage_remis` (compteurs seulement : ni numéro, ni montant) ;
- `app/templates/_fin_annee_nav.html` (onglet), `_fin_annee_aide.html` (aide du nouvel écran ; aide de Catégories mise à jour), `fin_annee_categories.html` (texte d'en-tête et note du détail) ;
- jeu inventé `tests/fixtures_fin_annee_categories.py` : paiements des clients ajoutés (voir plus bas) ;
- tests existants adaptés : `test_fin_annee_categories.py` (attendus recalculés à la date d'encaissement ; 3 tests ajustés : avoir de juin 2025, détail d'une ligne de revenu, libellé de la facture historique) ; numéro de version du schéma 11 → 12 dans `test_fin_annee.py`, `test_fin_annee_comptes.py`, `test_fin_annee_impot.py`, `test_fin_annee_rc54_classement.py`, `test_fin_annee_repetition.py`, `test_fin_annee_simulateur.py`, `test_fin_annee_alertes_quittancer.py` (même geste que le lot v11 pour la v10) ; `test_fin_annee_aide.py` : le nouvel écran ajouté à la liste (le test l'exige).

## Jeu de test inventé
Le jeu de 3 ans de « Catégories » reçoit des virements de clients rapprochés : chaque facture payée le 28 du même mois, sauf :
- **F-2026-03 payée en 2 fois sur 2 mois** (20.04 et 20.05.2026) ;
- **F-2026-10 jamais payée** ;
- **F-2026-10B** jamais payée → **marquée payée sans relevé** dans les tests ;
- **F-2026-06B** jamais payée → **exclue** (payée mais « à ne pas compter ») dans les tests ;
- **F-2026-09 payée à moitié** (20.10.2026) ;
- **F-2025-12 payée le 15.01.2026** (facture d'une autre année encaissée cette année) ;
- F-2025-05 payée nette de son avoir de 500 CHF ; facture historique payée et reliée.
Dans les tests, des relevés de novembre 2026 inventés ajoutent : le paiement de F-2026-10B (pas de double comptage), un paiement de client sans facture et un remboursement à un client.

## Tests réellement lancés (`HOME=/root`, `/root/venvs/rc25-test-venv/bin/python`)
- `tests.test_fin_annee_revenus_encaissement` : **30 tests OK** — calcul pur (4 : arrondi, versements par cumul exacts au centime avec TVA et rabais, règle « comptée », aucune dépendance) ; revenus à l'encaissement (5 : facture payée en 2 fois sur 2 mois, facture jamais payée absente, facture de 2025 encaissée en 2026, paiement sans facture et remboursement, paiement classé en produit compté une seule fois) ; arbitrage (12 : défauts et bénéfice recalculé indépendamment, facture marquée payée sans relevé, facture exclue, facture en partie payée, facture jamais payée, « Remettre comme avant » et rien ne s'efface, refus, choix lié au numéro, **ni la facture ni le grand livre ne changent**, pas de double comptage quand le relevé arrive, année précédente, effet sur l'impôt) ; migration (2 : **v12 additive et retour_v11 exact**, retours plus anciens) ; écran (7 : liste, groupes, boutons, clic puis « Remettre », année vide, lien depuis Catégories, journal en compteurs, garde d'accès / méthodes / drapeau éteint, base indisponible).
- `tests.test_fin_annee_categories` : **33 tests OK** (adaptés à la nouvelle règle).
- **Suite complète** (`outils/run_tests_parallel.py -j 3`, 117 modules, en lots) :
  - lot 1 (59 modules) : lancé une fois, lots internes 1 à 22 OK (1 491 tests), puis les lots 23-24 relancés à part (ma limite de 595 s était atteinte, machine plus lente) : 184 tests OK → **1 675 tests OK** (`revenus-encaissement-suite-1.txt`, `-1bis.txt`) ;
  - lot 2a (29 modules) : 1re passe **1 échec réel** — `test_rc10` interdit `overflow-wrap:anywhere` dans les feuilles de style, que j'avais mis dans le nouvel écran ; corrigé (`break-word`), relancé : **453 tests OK (5 échecs attendus, comme avant)** (`-suite-2a-echec-rc10.txt` puis `-suite-2a.txt`) ;
  - lot 2b (29 modules) : **405 tests OK (4 échecs attendus, comme avant)** (`-suite-2b.txt`) ;
  - total : **2 533 tests, 0 échec** (= 2 503 du lot précédent + 30 nouveaux).
- Après la dernière retouche (phrase sous chaque facture, largeur des boutons) : `test_fin_annee_revenus_encaissement`, `test_fin_annee_categories`, `test_fin_annee_aide`, `test_fin_annee_mobile`, `test_rc10` relancés : **116 tests OK** (`revenus-encaissement-nouveaux-tests.txt`).
- **Recette navigateur** (instance jetable, un seul Chromium, bureau 1280 px sombre et clair, téléphone 390 px) : **59/59 PASS**, aucune erreur JavaScript, pas de débordement horizontal, boutons ≥ 44 px sur téléphone (`revenus-encaissement-navigateur.txt`).

## Captures (jeu inventé, relues à l'écran) — `docs/rapports/BILL-REVENUS-ENCAISSEMENT-captures/`
- `…-1-categories-avril-2026-encaissements.png` : avril 2026, revenus 15 600 CHF = paiement de F-2026-04 (28.04) + 1er versement de F-2026-03 (20.04, « versement 1 sur 2 »), détail ouvert avec date de banque, facture réglée et pièce. Mars 2026 (facture F-2026-03 émise) : « Aucun revenu » (vérifié par la recette).
- `…-2-factures-a-arbitrer-avant.png` : 4 factures, toutes « Pas encore payée » / « À ne pas compter » ; bénéfice 6 350 CHF dans les deux lignes ; « Vos choix ne changent rien pour l'instant ».
- `…-3-factures-a-arbitrer-apres-choix.png` : F-2026-10B marquée payée (comptée, +4 800), F-2026-06B payée mais à ne pas compter, F-2026-09 à compter (+4 200, le reste seulement), F-2026-10 pas comptée ; bénéfice 6 350 → 15 350 CHF, « Effet de vos choix : +9 000,00 CHF (2 factures comptées en plus) » ; comptées 9 000 / pas comptées 19 200 / marquées payées 2 ; bouton « Remettre comme avant ».
Chacune en `bureau-1280-sombre`, `bureau-1280-clair` et `telephone-390-sombre`. Relecture : une première passe montrait une phrase répétée (« Pas comptée — Pas comptée dans la projection… ») et un bouton « Remettre comme avant » sur toute la largeur ; corrigé, recette relancée, captures relues.

## Défauts restants / limites connues
1. **Seuls Catégories et le nouvel écran suivent la règle « à l'encaissement »**. Le grand livre, son export pour la fiduciaire, la Vue d'ensemble, la page Impôt et les fiches « Et si ? » comptent toujours les factures à leur date (décisions 1 et 2).
2. Le nouvel écran arbitre le **bénéfice** projeté, pas le **bilan** projeté : les débiteurs au 31.12 du grand livre ne changent pas selon les choix.
3. **Factures d'années précédentes encore impayées** : pas listées (seulement les factures de l'année choisie). Payées cette année, elles comptent bien dans les paiements reçus de cette année.
4. Une facture qui **« semble déjà payée »** (paiement du même montant dans le relevé, pas encore rapproché) n'est pas signalée dans la liste : il faut la rapprocher dans « Paiements et factures » (elle disparaît alors de la liste). Le grand livre continue de le signaler.
5. Mandats encore à facturer (carnet de commandes) : retirés de la projection quand leur paiement attendu (fin du mois + délai) tombe après le 31.12 ; pas arbitrables un par un.
6. Un paiement de client rangé en « Débiteurs » sans facture reliée est compté en revenu (dit « pas encore relié à une facture ») ; un paiement pas encore classé du tout reste hors catégories (encadré « pas encore classé »), comme avant.
7. Un paiement rapproché d'une facture mais classé à la main en produit (3…) compte une seule fois, par son classement (testé) ; le grand livre signale déjà ce classement comme une erreur.
8. TVA : la part de TVA d'un paiement n'est pas un revenu (la société n'est pas assujettie ; le grand livre signale toute facture avec TVA).
9. Le jeu de test de « Catégories » a changé (paiements ajoutés) : les captures de BILL-CATEGORIES-COULEUR ont été faites avec l'ancienne règle et l'ancien jeu ; elles ne sont plus à jour pour les revenus.
10. Construction du jeu inventé lente (~34 s d'écritures disque) : le nouveau fichier de test la fait une seule fois.

## Décisions à faire valider par le propriétaire (à poser par le pilote)
1. **Grand livre et export pour la fiduciaire** : ils comptent aujourd'hui les revenus à la date de la facture. Les garder ainsi (recommandé : c'est la façon habituelle de tenir des comptes complets ; à confirmer avec la fiduciaire) ou les passer aussi à la date d'encaissement ?
2. **Impôt, Et si ? et Vue d'ensemble** : utiliser le « bénéfice avec vos choix » de « Factures à arbitrer » à la place du bénéfice du grand livre ? (Recommandé : oui pour Impôt et Et si ?, une fois l'écran validé.)
3. **Lister aussi les factures d'années précédentes encore impayées** dans « Factures à arbitrer » ? (Recommandé : oui, dans un lot suivant.)
4. **Paiement de client sans facture reliée** : le compter en revenu à sa date (fait) ou l'écarter tant qu'il n'est pas relié ?

## Relecture du pilote (02/12 ~17:55 WITA)
- Suite complète rejouée ici (`run_tests_parallel.py -j 3`, 2 533 tests) : **1 échec réel non vu par la mission** — `test_fin_annee_rc55_haut` (règle du propriétaire du 01/12 : après un clic, retour EN HAUT avec le message, aucune ancre) : `arbitrage_retour` renvoyait `…?annee=2026#f<id>`. Corrigé (redirection sans ancre) ; test unitaire et recette navigateur alignés sur la règle. `journaux/fonc/revenus-encaissement-suite-pilote.txt`.
- Après correction : rc55_haut + revenus_encaissement 36/36 ; recette navigateur 60 PASS (`journaux/fonc/revenus-encaissement-navigateur-pilote.txt`, captures jetables hors dépôt) ; suite complète rejouée par preparer_release sur le commit rc59.
- Migration v10 → v12 essayée sur une copie de la base de production (voir docs/RC59-NOTES.md).

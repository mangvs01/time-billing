# BILL-ALERTES-QUITTANCER — « Vu, ne plus afficher » sur les alertes du grand livre (02/12/2026)

Retour du propriétaire (page de feu vert rc57, carte 2) : « ok mais en fait on ne peut pas quittancer ces messages… ».
Point de départ : 9.2-rc57 (d4100c5). **Aucun commit, aucun push, aucun déploiement. Version inchangée** (le pilote prépare rc58). Toutes les données des tests et des captures sont inventées.

## Ce qui change pour le propriétaire
- Dans **Fin d'année → Grand livre → 1. Contrôles**, chaque alerte « À regarder » qui n'avait pas de bouton a maintenant **« Vu, ne plus afficher »**.
- Un clic la retire de la liste **pour cet exercice et pour cette situation précise**. Si la situation change (un nouveau paiement, un autre montant), l'alerte revient d'elle-même.
- Sous la liste, une ligne repliée **« Alertes quittancées (N) »** les montre, avec « Vue le JJ.MM.AAAA » et un bouton **« Réafficher »**. Rien n'est jamais effacé de la base.
- Une alerte vue disparaît aussi de la **Vue d'ensemble**. Dans le **fichier Excel pour la fiduciaire**, elle reste, précédée de « Attention (marquée « vue » le JJ.MM.AAAA) — ».
- Si la page est restée ouverte et que la situation a changé avant le clic, rien n'est enregistré, et la page le dit (« La situation a changé depuis l'affichage… »).

## 1. Inventaire des alertes « À regarder » du grand livre
| Clé | Texte (début) | D'où elle vient | Bouton avant | Après |
|---|---|---|---|---|
| `actif_passif` | « Bilan non affiché : saisissez d'abord les soldes d'ouverture… » | `construire`, bilan sans ouverture | aucun | **Vu** |
| `banque` | « Compte UBS du grand livre (…) ≠ solde du dernier relevé (…) » | `construire`, solde calculé ≠ solde du dernier relevé | aucun | **Vu** |
| `releves` (aucun relevé) | « Aucun relevé UBS importé… » | `construire`, aucun import | aucun | **Vu** |
| `releves` (premier relevé tardif) | « Le premier relevé commence le … » | `construire` | « C'est normal : pas de mouvements avant cette date » | inchangé |
| `non_classes` | « N mouvements UBS pas encore classés… » | `construire`, mouvements au compte d'attente | aucun | **Vu** |
| `tva` | « N factures ou avoirs comportent de la TVA… » | `construire`, factures/avoirs avec TVA | aucun | **Vu** |
| `debiteurs_negatifs` | « Les débiteurs sont négatifs au 31/12… » | `construire` | aucun | **Vu** |
| `paiements_non_rapproches` | « N paiements reçus (…) pas encore rapprochés… » | `alertes_suivi` | aucun | **Vu** |
| `historiques_a_confirmer` | « N paiements reçus (…) correspondent chacun… à une facture historique » | `alertes_suivi` | aucun | **Vu** |
| `deja_recus` (une par facture) | « La facture … semble déjà payée… » | `alertes_suivi` | « Rapprocher » / « Ce n'est pas elle » | inchangé |
| `factures_anciennes` | « N factures ouvertes (…) échues avant le premier relevé… » | `alertes_suivi` | aucun | **Vu** |
| `encaissement_en_produit` | « N encaissements classés en produit (compte 3…)… » | `alertes_suivi` | aucun | **Vu** |
| `travaux_en_cours_gardes` | « Des travaux en cours sont saisis à l'ouverture mais aucun coût horaire… » | `alertes_suivi` | aucun | **Vu** |
| `exercice_autre` | « Cet exercice n'est pas l'année en cours… » | `alertes_suivi` | aucun | **Vu** |
| `seuil_tva` à 80 % | « …approche le seuil… (alerte dès 80 %) » | `alerte_seuil_tva` | « C'est volontaire : ne pas dépasser le seuil » | inchangé |
| `seuil_tva` « volontaire », marge sous 5 % | « Seuil de TVA : il ne reste que … » | `alerte_seuil_tva` | « Annuler « c'est volontaire » » | inchangé |
| `seuil_tva` atteint, sans « volontaire » | « …atteint ou dépasse le seuil… » | `alerte_seuil_tva` | aucun | **Vu** |

Les lignes « OK », « Info » et « Bloquant » ne se quittancent pas.

## 2. Règle de la clé de chaque alerte
Une alerte vue est enregistrée avec : l'exercice, son type (clé), sa **situation** (l'ensemble des éléments qui la rendent unique) et le texte vu.
**Règle commune** : l'alerte reste masquée tant que la situation du moment est **contenue** dans celle qui a été vue (rien de nouveau). Dès qu'un élément nouveau apparaît, elle revient.
Exemple : 8 mouvements non classés marqués « vus » ; le propriétaire en classe un → 7, l'alerte reste masquée (et le texte « 7 mouvements » est à jour dans la liste repliée) ; un nouveau mouvement arrive → elle revient.

| Clé | Situation enregistrée | Elle revient quand… |
|---|---|---|
| `actif_passif` | « ouverture absente » | jamais d'elle-même pour cet exercice (disparaît quand les soldes d'ouverture sont saisis) |
| `banque` | solde calculé, solde du dernier relevé et date de fin du dernier relevé | l'un des deux soldes ou le dernier relevé change |
| `releves` (aucun relevé) | « aucun relevé » | jamais d'elle-même (disparaît au premier import) |
| `non_classes` | les mouvements au compte d'attente | un mouvement non classé nouveau apparaît |
| `tva` | les factures avec TVA (et les avoirs avec TVA, par une empreinte) | une facture ou un avoir avec TVA nouveau apparaît |
| `debiteurs_negatifs` | le montant des débiteurs au 31/12 (au centime) | ce montant change |
| `paiements_non_rapproches` | les paiements reçus pas rapprochés | un paiement non rapproché nouveau arrive |
| `historiques_a_confirmer` | les paires paiement + facture historique proposées | une paire nouvelle apparaît |
| `factures_anciennes` | les factures échues avant le premier relevé | une facture ancienne nouvelle apparaît |
| `encaissement_en_produit` | les encaissements classés en produit | un encaissement nouveau est classé en produit |
| `travaux_en_cours_gardes` | le montant des travaux en cours d'ouverture | ce montant change |
| `exercice_autre` | « exercice autre » | jamais d'elle-même pour cet exercice |
| `seuil_tva` (atteint, sans « volontaire ») | le seuil et la tranche de 5 % du seuil où se trouve le chiffre d'affaires projeté | le seuil change ou le chiffre d'affaires change de tranche (5 % du seuil) |

Un autre exercice n'est jamais touché. « Réafficher » passe toutes les alertes vues de ce type et de cet exercice à « réaffichée » (la ligne reste, avec sa date).

## 3. Base de données (fin-annee.db)
- **Schéma v11, additif** : une table créée, `fin_alerte_vue` (+ un index, + deux déclencheurs : aucune ligne ne s'efface, une ligne ne se modifie que pour passer de « active » à « réaffichée »). `fin_avis` et sa contrainte CHECK ne sont pas touchées.
- **Retour arrière** : `schema.retour_v10()` (même méthode que `retour_v9`) retire la table et remet la version à 10 ; idempotent. Testé : base v10 → v11 → gestes → `retour_v10` = **exactement** la base d'avant (schéma et toutes les lignes). `retour_v9`, `retour_v8` et `rollback` retirent aussi la v11.
- La sauvegarde JSON de Fin d'année inclut la table d'office (testé : relue à l'identique). Journal : codes `alerte_vue` / `alerte_reaffichee`, compteur seulement.

## 4. Fichiers modifiés
- Nouveau : `app/fin_annee/grandlivre/quittances.py` (règle, lecture, enregistrement).
- `app/fin_annee/grandlivre/service.py` : situation de chaque alerte dans `construire`, `alertes_vues` dans le résultat, `marquer_vue`, `reafficher_vue`.
- `app/fin_annee/schema.py` (v11, `retour_v10`), `app/fin_annee/journal.py` (2 codes), `app/fin_annee/web.py` (2 routes POST : `/fin-annee/grand-livre/vu` et `/vu/reafficher`), `app/templates/fin_annee_grand_livre.html`, `app/fin_annee/grandlivre/export.py`.
- Tests : nouveau `tests/test_fin_annee_alertes_quittancer.py` (28 tests) ; 7 tests existants qui figeaient « version 10 » ou la liste des tables mis à jour pour la v11 (seul changement : 10 → 11, ajout de `fin_alerte_vue`).
- Recette navigateur : `tests/browser/recette-alertes-quittancer.{py,js}`.

## 5. Tests réellement lancés
- `tests.test_fin_annee_alertes_quittancer` : **28 tests OK** — un test par type d'alerte (quittancer → disparaît ; Réafficher → revient ; situation qui change → revient), les 3 alertes qui gardent leur bouton, la règle « rien de nouveau », le clic sur une situation périmée, rien ne s'efface, le journal, la vue d'ensemble et l'Excel, la sauvegarde, la migration et les retours, l'écran, la protection d'accès.
- **Suite complète Billing** en deux lots (`outils/run_tests_parallel.py -j 3`, `/root/venvs/rc25-test-venv/bin/python`) :
  - lot 1 (58 modules) : **1 647 tests OK** (`journaux/fonc/alertes-quittancer-suite-1.txt`) ;
  - lot 2 (57 modules) : **823 tests OK (9 échecs attendus)** (`journaux/fonc/alertes-quittancer-suite-2.txt`) ;
  - total : **2 470 tests, 0 échec**. Une première passe du lot 1 avait 6 puis 1 échec, tous dus aux tests qui figeaient la version 10 ; corrigés puis tout le lot 1 relancé.
- Recette navigateur (instance jetable, un seul Chromium, `HOME=/root`, 1280 puis 390 px) : **29/29 PASS**, aucune erreur JavaScript, pas de débordement horizontal (`journaux/fonc/alertes-quittancer-navigateur.txt`).

## 6. Captures (jeu inventé, relues à l'écran) — `docs/rapports/BILL-ALERTES-QUITTANCER-captures/`
- `bureau-1280-1-a-regarder-avec-boutons.png`, `telephone-390-1-…` : la liste avec les boutons « Vu, ne plus afficher » (7) ; le premier relevé et « semble déjà payée » gardent les leurs.
- `bureau-1280-2-apres-un-clic.png`, `telephone-390-2-…` : après deux clics (compte UBS, paiements), le message en haut, la liste sans elles, « Alertes quittancées (2) » repliée.
- `bureau-1280-3-alertes-quittancees-depliee.png`, `telephone-390-3-…` : la ligne dépliée, avec « Vue le 02.12.2026 » et « Réafficher ».
- Défaut des captures seulement : au bureau (capture 3), la barre de gauche apparaît au milieu à cause du défilement. La barre d'onglets fixe du téléphone est masquée pendant la capture. La page elle-même s'affiche normalement.

## 7. À faire valider par le propriétaire
1. Une alerte vue disparaît aussi de la Vue d'ensemble, mais reste dans l'Excel de la fiduciaire, marquée « vue ». (Recommandation : oui.)
2. Le dépassement du seuil de TVA (sans « volontaire ») peut aussi être marqué « vu » ; il revient à chaque tranche de 5 % du seuil. (Recommandation : garder ; autre choix : ne jamais permettre de le masquer.)
3. Trois alertes ne reviennent jamais d'elles-mêmes dans l'exercice (bilan sans soldes d'ouverture, aucun relevé importé, exercice autre que l'année en cours), parce que leur situation ne change pas ; seul « Réafficher » les remet. (Recommandation : accepter.)
4. Hors du périmètre : la page Trésorerie affiche encore ses propres alertes (paiements non rapprochés, etc.) sans bouton « vu ». À décider si on y étend la même chose.

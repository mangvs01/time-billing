# BILL-CATEGORIES-COULEUR — Revenus et dépenses principaux, en couleur, par année / semestre / mois (02/12/2026)

Demande du propriétaire (02/12) : « ça serait bien d'avoir sur billing et adhoc les catégories avec couleur des dépenses principales et revenus principaux, année par année, semestre par semestre, mois par mois ».
Point de départ : 9.2-rc57 + BILL-ALERTES-QUITTANCER (481fa85). **Aucun commit, aucun push, aucun déploiement, version inchangée, aucune migration de base.** Toutes les données des tests et des captures sont inventées.

## Ce qui change pour le propriétaire
- Nouvel onglet **Fin d'année → Catégories** (entre « Grand livre » et « Bilan de l'an dernier »).
- En haut : **Année / Semestre / Mois**, puis **← période d'avant · période affichée · période suivante →**, et un saut direct vers chaque année disponible (même mois ou même semestre).
- Deux blocs côte à côte (l'un sous l'autre sur téléphone) : **Revenus principaux** et **Dépenses principales**. Pour chacun :
  - le total de la période, et la comparaison avec la période d'avant (« ↑ en hausse de … / ↓ en baisse de … par rapport à mars 2025 (…) ») ;
  - une barre de répartition (un segment coloré par catégorie) ;
  - un tableau : pastille de couleur, **nom de la catégorie et son numéro de compte, montant en CHF, part en %**, petite barre, et l'écart avec la période d'avant (↑ / ↓ et le montant, « nouveau », « = inchangé ») ;
  - les 7 plus grosses catégories une à une, le reste dans **« Autres (N catégories) »** avec leurs noms écrits dessous (s'il n'en reste qu'une, elle est montrée : pas d'« Autres » d'une seule) ;
  - les catégories **en négatif** (remboursements plus élevés que les dépenses, rabais et avoirs côté revenus) listées à part, comptées en moins, avec le « total après ces montants » ;
  - les catégories **présentes la période d'avant mais plus maintenant**.
- **Clic sur une catégorie** (ou sur « Autres ») : la liste des écritures qui la composent (date, quoi, pièce, montant), sous les blocs, avec « Fermer le détail ».
- Si des mouvements UBS de la période ne sont pas encore classés, un encadré le dit (« 1 mouvement UBS de cette période n'est pas encore classé (45,00 CHF) : il n'est dans aucune catégorie. Les classer. »).
- Aide repliée « À quoi sert cet écran ? » comme sur les autres écrans.

## Règles retenues (à faire valider, voir la fin)
1. **Seul le réel compte** : factures émises (et avoirs, factures historiques validées) **à leur date de facture**, mouvements du compte UBS classés **à leur date de banque**. Les projections du grand livre (« prévu ») ne sont jamais comptées.
2. **Les catégories sont les comptes du plan comptable** déjà utilisés par le classement de Billing : rien n'est inventé. Côté d'un compte, fixe :
   classe 3 → revenu (les réductions de produits 3800 comptent en moins) ; libellé commençant par « Produit » (produits financiers 6950, produits hors exploitation 8100) → revenu ; classes 4 à 8 sinon → dépense ; bilan (1, 2), clôture (9) et compte d'attente → jamais.
3. **Encaissements clients** : ils sont classés en débiteurs (bilan), jamais en catégorie ; le revenu est compté une seule fois, par la facture.
4. **Couleur stable** : par côté, les 8 catégories les plus importantes de **tout l'historique** reçoivent chacune une des 8 couleurs, dans un ordre fixe ; les suivantes sont en gris, « Autres » en gris clair. La couleur suit la catégorie, jamais son rang dans la période (vérifié : même couleur dans les 34 mois, les semestres et les années du jeu de test).
5. **Parts** arrondies au dixième par la méthode du plus fort reste : elles font toujours exactement 100,0 %.
6. **Première période** sans données avant elle : pas de comparaison (« Pas de comparaison : aucune donnée avant 2024. ») plutôt que « nouveau » partout. On ne peut pas aller au-delà du mois/semestre/année en cours, ni avant la première année qui a des données.

## Palette et accessibilité
- Palette catégorielle de référence à 8 teintes (bleu, orange, turquoise, jaune, rose, vert, violet, rouge), **une version claire et une version sombre** (le thème sombre de Billing a ses propres teintes, pas une inversion).
- Contrôlée avec le validateur de palettes : **sombre** (fond #1b1e22) : tous les contrôles PASS (séparation pour les daltonismes ΔE ≥ 10,1, contraste ≥ 3:1 partout). **Clair** (fond blanc) : séparation PASS (ΔE ≥ 11,8), mais 4 teintes sont sous 3:1 de contraste → compensé comme l'exige la règle : **le nom, le montant et la part sont toujours écrits à côté de la couleur**, jamais la couleur seule ; la barre de répartition a une description lue par les lecteurs d'écran.
- Flèches doublées de texte (« en hausse de », signe + / −) ; en-têtes de tableau, cibles tactiles ≥ 44 px sur téléphone, pas de débordement horizontal à 390 et 1280 px.

## Module de calcul réutilisable (pour Akin Bilan Société, mission jumelle AK-BILAN-21)
- `app/fin_annee/categories/calcul.py` : **bibliothèque standard seulement** (dataclasses, datetime), aucun import de Billing, aucun import relatif, aucune base ni fichier. Testé : il se charge seul depuis son fichier, hors du paquet.
- Contenu : périodes (`periode`, `periode_de`, `precedente`, `suivante`, `decaler`, titres en français), `couleurs` (rangs stables), `teinte` (clair / sombre / nom), `parts_dixiemes` (plus fort reste), `repartition` (top N + Autres + négatives + comparaison + disparues), `composantes` (écritures d'une catégorie ou d'« Autres »), `analyse` (les deux blocs d'une période).
- Entrée : une liste de `Ligne(date, categorie, libelle_categorie, cote, montant, libelle, piece)` ; sortie : dictionnaires simples, montants en centimes. Akin n'a qu'à fournir ses lignes.
- `app/fin_annee/categories/service.py` est l'adaptateur **propre à Billing** (lit les écritures réelles du grand livre existant, lecture seule).

## Fichiers
Nouveaux :
- `app/fin_annee/categories/__init__.py`, `app/fin_annee/categories/calcul.py` (module pur), `app/fin_annee/categories/service.py` (adaptateur Billing) ;
- `app/templates/fin_annee_categories.html` (écran) ;
- `tests/fixtures_fin_annee_categories.py` (jeu inventé sur 3 ans), `tests/test_fin_annee_categories.py` (33 tests) ;
- `tests/browser/recette-categories-couleur.{py,js}` (recette navigateur) ;
- `docs/rapports/BILL-CATEGORIES-COULEUR-captures/` (13 captures), ce rapport, journaux `journaux/fonc/categories-couleur-*.txt`.

Modifiés :
- `app/fin_annee/web.py` : route GET `/fin-annee/categories` (même garde d'accès et même drapeau que le reste de Fin d'année ; lecture seule) ;
- `app/fin_annee/journal.py` : code `categories_ouvert` (compteur seulement : aucun montant, aucune catégorie) ;
- `app/templates/_fin_annee_nav.html` : lien « Catégories » ; `app/templates/_fin_annee_aide.html` : texte d'aide de l'écran (3 phrases) ;
- `tests/test_fin_annee_aide.py` : l'écran ajouté à la liste des écrans (le test l'exige : « un écran Fin d'année a été ajouté : mettre à jour l'aide ET ce test ») — seul changement de test existant.

Aucune table, aucune migration, aucun calcul existant touché (le grand livre est relu tel quel).

## Jeu de test inventé (3 ans, janvier 2024 → octobre 2026, « aujourd'hui » = 18.11.2026)
Loyer, salaires (dès mars 2024), charges sociales trimestrielles, informatique, téléphone, frais bancaires, assurance annuelle, fiduciaire annuelle ; **mois creux** (août 2025 : ni mouvement ni facture) ; **mois sans revenu** (août 2024, juillet 2026) ; **catégorie qui disparaît** (sous-traitance, 2024 seulement) ; **catégorie qui apparaît** (publicité, dès septembre 2025) ; **remboursements** (voyage : remboursement de 1 000 CHF > dépense en avril 2025 ; garage : remboursement partiel en février 2026) ; **avoir** de 500 CHF (juin 2025) ; produits financiers et vente d'un ancien ordinateur (revenus hors honoraires) ; une facture historique ; un mouvement laissé non classé (octobre 2026). 31 factures, 230 lignes lues.

## Tests réellement lancés
- `tests.test_fin_annee_categories` : **33 tests OK**, dont :
  - module pur (12) : périodes (bissextile, passage d'année, clés invalides), parts = 100,0 % exactement, top 7 + Autres, 8 catégories sans Autres, remboursement hors parts, couleur qui suit la catégorie, 8 couleurs puis gris, comparaison hausse/baisse/égal/nouveau/disparue, détail d'« Autres », période vide, **aucune dépendance** (analyse du code + chargement autonome) ;
  - jeu 3 ans (11) : **chaque catégorie de chaque mois (34), semestre (6) et année (3), des deux côtés = 86 blocs, recalculée indépendamment au centime** ; mois creux ; mois sans revenu ; disparition / apparition ; remboursements et avoir ; produits financiers en revenus ; non classés ; couleur identique dans toutes les périodes ; bornes de navigation ; détail ; **lecture seule** (empreinte de toutes les tables des deux bases identique avant / après, sauf le journal) ;
  - écran (10) : deux blocs, valeurs et étiquettes écrites à côté de chaque couleur, teintes sombres, comparaison, clic → détail, navigation, journal (compteur seulement), garde d'accès / drapeau éteint (404) / POST refusé (405), base indisponible (message clair).
- **Suite complète Billing** en deux lots (`outils/run_tests_parallel.py -j 3`, `/root/venvs/rc25-test-venv/bin/python`) :
  - lot 1 (59 modules) : **1 680 tests OK** (`journaux/fonc/categories-couleur-suite-1.txt`) ;
  - lot 2 (57 modules) : **823 tests OK (9 échecs attendus, comme avant)** (`journaux/fonc/categories-couleur-suite-2.txt`) ;
  - total : **2 503 tests, 0 échec** (= 2 470 du lot précédent + 33 nouveaux). Relance après la dernière retouche visuelle : `test_fin_annee_categories`, `test_fin_annee_aide`, `test_fin_annee_mobile` = 48 tests OK (`journaux/fonc/categories-couleur-nouveaux-tests.txt`).
- **Recette navigateur** (instance jetable, un seul Chromium, `HOME=/root`, bureau 1280 px thème sombre, bureau 1280 px thème clair, téléphone 390 px) : **55/55 PASS**, aucune erreur JavaScript, pas de débordement horizontal (`journaux/fonc/categories-couleur-navigateur.txt`). Une première passe avait montré à l'écran (capture claire) la colonne « Par rapport à … » qui dépassait du cadre : corrigé (en-tête sur deux lignes), recette relancée, captures relues.

## Captures (jeu inventé, relues à l'écran) — `docs/rapports/BILL-CATEGORIES-COULEUR-captures/`
- `bureau-1280-sombre-1-annee-2024.png` (et `-clair-`, `telephone-390-`) : 2024, 7 dépenses + « Autres (2 catégories) », pas de comparaison (première année).
- `…-2-mois-avril-2025.png` : avril 2025 comparé à mars, « nouveau », « = inchangé », remboursement de voyage listé à part, charges sociales « présentes en mars mais pas en avril ».
- `…-3-detail-loyer.png` : clic sur « Loyer » → l'écriture du mois avec sa pièce (relevé UBS, référence).
- `…-4-semestre-2025-S2.png` : 2e semestre 2025, la publicité apparaît (« nouveau »), deux catégories disparues avec leur couleur.
- `bureau-1280-sombre-5-mois-creux-aout-2025.png` : août 2025, « Aucun revenu » / « Aucune dépense », rien de cassé.

## Défauts restants / limites connues
1. **Couleurs stables tant que l'ordre d'importance de l'historique ne change pas** : elles sont recalculées à chaque affichage (aucune table). Si un nouvel import fait passer une catégorie devant une autre dans le classement des 8 plus importantes de tout l'historique, deux couleurs peuvent s'échanger. Les figer définitivement demanderait une petite table (migration v12) — décision ci-dessous.
2. **Au-delà de 8 catégories dans l'historique**, les suivantes sont grises (nom et montant toujours écrits) ; une catégorie colorée regroupée dans « Autres » apparaît en gris dans « Autres ».
3. **Revenus à la date de facture, dépenses à la date de paiement** (c'est le grand livre de Billing) : un mois peut montrer des honoraires facturés mais pas encore encaissés.
4. Compte « Charges et produits exceptionnels » (8500, mixte) rangé en dépenses : un gain exceptionnel y apparaît en négatif.
5. **Temps de calcul** : le grand livre de chaque année disponible (12 au plus) est recalculé à chaque affichage : 0,23 s pour 3 ans fictifs ; non mesuré sur la copie de production (interdit ici).
6. Barres seulement (pas d'anneau) : choix assumé, les barres se lisent mieux et la consigne permettait l'un ou l'autre.
7. Pas d'export (Excel / PDF) de cet écran.
8. « adhoc » / **Akin Bilan Société n'est pas modifié** ici (mission jumelle AK-BILAN-21) : le module `calcul.py` est prêt à y être copié.
9. Un fichier d'essai à moi, `journaux/fonc/categories-tmp/essai.py` (non suivi, sans donnée réelle), n'a pas pu être effacé : la suppression de fichiers m'est refusée. À effacer à la main ou à ignorer.

## Décisions à faire valider par le propriétaire
1. **Revenus = factures émises à leur date** (comme le grand livre) **ou** encaissements à leur date de banque ? (Recommandé : factures, comme aujourd'hui ; l'autre choix ferait apparaître les mois de paiement.)
2. **Nombre de catégories montrées** : 7 + « Autres » (recommandé) ou 6 + « Autres ».
3. **Figer les couleurs pour toujours** (petite table, migration additive v12) ou garder le calcul actuel (recommandé pour ce premier essai : aucune migration).
4. **Place de l'écran** : onglet « Catégories » dans Fin d'année (fait) ; à mettre aussi dans la Vue d'ensemble si le propriétaire le souhaite.

## Mise à jour du 02/12/2026 (BILL-REVENUS-ENCAISSEMENT)
Le propriétaire a choisi (décision 1 ci-dessus) : **les revenus comptent à la date d'encaissement**, plus à la date de la facture. Règle 1 et défaut 3 remplacés en conséquence ; le jeu de test a reçu des paiements de clients ; les captures de ce rapport montrent encore l'ancienne règle côté revenus. Voir docs/rapports/BILL-REVENUS-ENCAISSEMENT.md.

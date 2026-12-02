# RC58 — alertes quittancées + catégories en couleur (02/12/2026)

Version **9.2-rc58** = rc57 (en ligne depuis le 02/12 14:27 WITA) + BILL-ALERTES-QUITTANCER (481fa85) + BILL-CATEGORIES-COULEUR (e74d37d).
Branche `wip/bill-rc54-classement-20261130`. Rien n'est mis en ligne sans le feu vert du propriétaire (date du jour à Zurich).

## Ce qui change (détail : docs/rapports/BILL-ALERTES-QUITTANCER.md et docs/rapports/BILL-CATEGORIES-COULEUR.md)
1. **Grand livre, « À regarder »** (retour du propriétaire, page rc57 carte 2 : « on ne peut pas quittancer ces messages ») : « Vu, ne plus afficher » sous chaque alerte, pour l'exercice et la situation précise ; l'alerte revient si un élément nouveau apparaît ; « Alertes quittancées (N) » repliée sous la liste, avec « Réafficher ». Rien ne s'efface.
2. **Nouvel onglet « Catégories »** (demande du 02/12, tâche #545) : revenus et dépenses principaux par année, semestre ou mois, comparés à la période d'avant ; 7 catégories + « Autres », couleur stable par compte du plan comptable (clair et sombre) ; détail des écritures au clic ; remboursements supérieurs aux dépenses et catégories disparues montrés à part ; réel seulement (pas les projections), lecture seule.

## Base de données
- Schéma Fin d'année **v11, additif** (table `fin_alerte_vue` + 2 déclencheurs de protection). Migration faite au premier écran Fin d'année ouvert.
- **Essai du pilote sur une COPIE de la base de production** (02/12 ~16:00 WITA, copie en mémoire /dev/shm puis effacée par shred, original ouvert en lecture seule) : v10 → v11, objets ajoutés `fin_alerte_vue`, `fin_alerte_vue_figee`, `fin_alerte_vue_gardee` ; seul `fin_meta` (numéro de version) change ; intégrité OK ; `schema.retour_v10()` redonne exactement les objets et les lignes d'avant. Outil : /root/handoffs/outils/essai_migration_finannee_v11.py.
- L'écran « Catégories » n'écrit rien (un compteur d'ouverture dans le journal, sans montant ni catégorie). La base de facturation reste en lecture seule.

## Tests
- Suite complète rejouée par le pilote sur e74d37d : **2503 OK** (9 échecs attendus).
- Recette navigateur catégories : 55/55 ; captures (données inventées) : docs/rapports/BILL-ALERTES-QUITTANCER-captures/, docs/rapports/BILL-CATEGORIES-COULEUR-captures/.

## À faire valider par le propriétaire (page de feu vert)
- Alertes « Vu, ne plus afficher » ; écran Catégories ; détail au clic.
- Choix de ce premier essai : revenu à la date de la facture, dépense à la date du paiement ; 7 catégories + « Autres » ; couleurs recalculées (les figer = petite table en plus).

## Points connus
- Couleurs : un gros nouvel import qui change l'ordre des 8 plus grosses catégories de l'historique peut en échanger deux.
- Temps d'affichage mesuré sur données inventées seulement (0,23 s pour 3 ans).

## Retour arrière
- Code : conf prod-rc57 (copie figée 9.2-rc57-d4100c5). Base : `schema.retour_v10()` sur fin-annee.db (ou la sauvegarde prise par la procédure avant la mise en ligne).

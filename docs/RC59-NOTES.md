# RC59 — revenus à l'encaissement + factures à arbitrer (02/12/2026)

Version **9.2-rc59** = rc57 (en ligne depuis le 02/12 14:27 WITA) + tout rc58 (jamais mise en ligne : alertes quittancées 481fa85, Catégories en couleur e74d37d)
+ BILL-REVENUS-ENCAISSEMENT (retour du propriétaire sur la page rc58, carte 4 : « un revenu compte à la date d'encaissement seulement ; pour la projection du bilan,
tu dois me permettre d'arbitrer si les factures ont été payées ou pas, si elles doivent être comptabilisées ou pas »).
Branche `wip/bill-rc54-classement-20261130`. Rien n'est mis en ligne sans le feu vert du propriétaire (date du jour à Zurich).

## Ce qui change (détail : docs/RC58-NOTES.md et docs/rapports/BILL-REVENUS-ENCAISSEMENT.md)
1. Alertes du grand livre « Vu, ne plus afficher » (rc58, validé carte 1 de #547).
2. Onglet « Catégories » en couleur (rc58, validé cartes 2-3 de #547) — **revenus désormais à la date d'encaissement** (date de banque du paiement relié) ;
   facture non payée = dans aucune période ; paiement en plusieurs fois = à chaque versement ; détail : paiement + facture réglée + référence du relevé.
3. Nouvel écran **« Factures à arbitrer »** (Fin d'année) : factures de l'année non (entièrement) payées ; choix « Payée / Pas encore payée » et
   « À compter / À ne pas compter » ; bénéfice projeté avec les seuls paiements reçus puis avec les choix ; « Remettre comme avant ».
   Les choix ne modifient jamais la facture ni le grand livre (test).
4. Inchangés (à confirmer par le propriétaire, carte 3 de la page) : grand livre, export fiduciaire, Impôt, « Et si ? », Vue d'ensemble (revenu à la date de la facture).

## Base de données
- Schéma Fin d'année **v10 → v12, additif** : v11 `fin_alerte_vue` + 2 déclencheurs ; v12 `fin_facture_arbitrage` + index + 2 déclencheurs (rien ne s'efface, rien ne se modifie).
- **Essai du pilote sur une COPIE de la base de production** (02/12 ~17:50 WITA, copie /dev/shm par l'API de sauvegarde SQLite, original ouvert en lecture seule,
  copie effacée par shred) : v10 → v12, seuls des objets ajoutés, seul `fin_meta` change, intégrité OK ; `schema.retour_v10()` redonne exactement objets et lignes.
  Outil : /root/handoffs/outils/essai_migration_finannee_v12.py. Sur une autre copie (base de facturation comprise, effacée ensuite) : écran « Factures à arbitrer »
  2025 et 2026 et Catégories 2026 calculés sans erreur (< 0,1 s) ; seuls des nombres de lignes ont été lus.
- Retour arrière du seul lot v12 : `schema.retour_v11()` ; des deux lots : `schema.retour_v10()`.

## Tests
- Suite complète rejouée par le pilote sur l'arbre de la mission : voir journaux/fonc/revenus-encaissement-suite-pilote.txt (1 échec réel corrigé, voir le rapport) ; puis par preparer_release sur le commit rc59.
- Recette navigateur : 59/59 (1280 clair/sombre, 390) ; captures (données inventées) : docs/rapports/BILL-REVENUS-ENCAISSEMENT-captures/.

## Retour arrière
- Code : conf prod-rc57 (copie figée 9.2-rc57-d4100c5). Base : `schema.retour_v10()` sur fin-annee.db (ou la sauvegarde prise par la procédure avant la mise en ligne).

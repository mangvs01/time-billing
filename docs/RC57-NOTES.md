# RC57 — factures historiques rapprochables + fiches « Et si ? » préremplies (02/12/2026)

Version **9.2-rc57** = rc56 (en ligne depuis le 02/12 08:01 WITA) + BILL-RAPPROCHER-HISTORIQUE (fd014a7) + BILL-SIMU-PREREMPLI (5930f48).
Branche `wip/bill-rc54-classement-20261130`. Rien n'est mis en ligne sans le feu vert du propriétaire (date du jour à Zurich).

## Ce qui change (détail : docs/rapports/BILL-RAPPROCHER-HISTORIQUE.md et docs/rapports/BILL-SIMU-PREREMPLI.md)
1. **Paiements et factures** : un paiement pas encore rapproché se voit proposer les factures historiques validées de même montant (au centime), datées au plus tard le jour du paiement ; « Confirmer » / « Annuler », rien n'est relié d'office ; le paiement relié va en débiteurs (1100).
2. **Grand livre et trésorerie** : un paiement libre est d'abord attribué à une facture historique de même montant ; une facture numérotée n'est « déjà payée » que s'il reste un paiement libre ensuite.
3. **Alerte « semble déjà payée »** : une phrase par facture (paiement, date, payeur) et deux boutons (« Rapprocher » / « Ce n'est pas elle : la compter à encaisser »). Constat « volontaire, ne pas dépasser le seuil de TVA » mémorisé pour l'exercice.
4. **Fiches « Et si ? »** préremplies : montant = bénéfice prévu arrondi, cotisations lues dans le grand livre de l'an dernier, taux marginal 30 % et part imposée 70 % (estimations « à confirmer par la fiduciaire »), date = lendemain du dernier relevé ; « Garder ce taux pour les trois fiches ». La saisie de l'utilisateur passe toujours avant.

## Base de données
- Schéma Fin d'année **v10, additif** (3 tables créées : `fin_rapprochement_historique`, `fin_suivi_exclusion`, `fin_avis`). Migration faite au premier écran Fin d'année ouvert.
- **Essai du pilote sur une COPIE de la base de production** (02/12 ~11:25 WITA, copie en mémoire puis effacée par shred, original ouvert en lecture seule) : v9 → v10, 3 tables ajoutées, **aucune ligne des tables existantes modifiée**, intégrité OK ; `schema.retour_v9()` redonne exactement les tables et les lignes d'avant. Outil : /root/handoffs/outils/essai_migration_finannee.py.
- La base de facturation reste en lecture seule.

## Tests
- Suite complète rejouée par le pilote sur 5930f48 : **2442 OK** (9 échecs attendus).
- Captures (données inventées) : docs/rapports/BILL-RAPPROCHER-HISTORIQUE-captures/, docs/rapports/BILL-SIMU-PREREMPLI-captures/.

## À faire valider par le propriétaire (page de feu vert)
- Rapprochement : constats par exercice (reco : oui) ; priorité aux factures historiques même si le message cite un numéro (reco : accepter, cas rare) ; factures des années précédentes proposées (reco : garder).
- « Et si ? » : autres assurances du personnel (57xx) comptées dans la part de la société ; montant proposé = tout le bénéfice ; valeurs générales 5,3 % / 1,1 % / 30 % / 70 % / 10 % à faire relire par la fiduciaire.
- Après la mise en ligne : ouvrir « Paiements et factures », confirmer les factures historiques proposées, puis vérifier dans le grand livre que la facture qui « semblait déjà payée » est « à encaisser ».

## Retour arrière
- Code : conf prod-rc56 (copie figée 9.2-rc56-5398568). Base : `schema.retour_v9()` sur fin-annee.db (ou la sauvegarde prise par la procédure avant la mise en ligne).

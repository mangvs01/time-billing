# Time Billing 9.2-rc50 — notes de version (préparée, NON déployée)

rc50 = rc49 (en ligne depuis le 22/11/2026, lot « affaires / paiements » éteint) + deux changements dans ce lot. Aucune table, aucune colonne, aucun index ne change par rapport à rc49.

## Ce qui change
1. **Délai de paiement de 30 jours par défaut** (réponse du propriétaire du 22/11, page « billing-paiements-corrections », carte 5). Une facture sans délai saisi est relancée après 30 jours ; le délai reste modifiable facture par facture ou par mandat ; l'écran dit d'où vient le délai. Commit 07e39b0, détail dans `docs/rapports/BILL-AP-DELAI-30.md`.
2. **Affichage sur grand écran** : dans « Détail des mandats », la case pour confirmer un dépassement est entière (sa propre ligne sous le mandat) ; dans « Position des mandats actifs », la boîte orange prend toute la largeur. Commit 36bdb27, détail dans `docs/rapports/BILL-AP-AFFICHAGE-1280.md`.

Lot éteint (aucune des deux variables posée) : rendu identique à rc49, vérifié par `tests/test_ap_drapeau_eteint_rendu.py` sans toucher à ses références.

## Allumage
Procédure inchangée : `docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md` (deux lignes dans le fichier de réglages du service : `AFFAIRES_PAIEMENTS_ENABLED=1` et `AFFAIRES_PAIEMENTS_LANCEMENT=AAAA-MM-JJ`, le jour de l'allumage à Zurich ; le gabarit compose de production transmet déjà les deux variables). Retour arrière : retirer les deux lignes et redémarrer ; rien n'est supprimé.

Essai d'allumage du 22/11 sur une copie de la base (code rc49, lecture seule, copie effacée) : 2 factures émises ; celle d'avril 2026 présumée payée ; celle d'octobre 2026 « à confirmer ». Avec rc50, celle d'octobre a aussi dépassé ses 30 jours : elle apparaît « en retard » et « à confirmer » dès le premier jour (captures `docs/captures-affaires-paiements/rc50/*-j1-*`). Les 24 factures anciennes du registre restent hors de ce suivi.

## Points connus, non traités
- L'alerte du calendrier « Échéance de paiement atteinte » lit le réglage `cal_paiement_jours` (30 par défaut, non modifié en production) et non le délai de la facture : les deux concordent tant qu'aucun autre délai n'est saisi.
- Le premier jour, une même facture « en retard » et « à confirmer » occupe deux lignes de « À traiter » (cohérentes, redondantes).
- Non vérifié : thème clair, largeurs intermédiaires, navigateurs autres que Chromium, vrai téléphone.

## Tests
Suite complète sur 36bdb27 (avant le changement de numéro), relancée par le superviseur : 1411 tests, OK (5 échecs attendus). La suite du commit figé est relancée par `outils/preparer_release.py`.
